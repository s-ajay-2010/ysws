"""The own review pipeline: rounds, claims and decisions.

Rules:

* one pass per stage, in ``reviews.stages`` order; only the earliest undecided
  pass is open;
* a reviewer can't review their own project (or one shipping a repository
  they shipped themselves), checked when claiming and again when deciding;
  and every review stage of a
  round (first pass, second pass and any custom review) is done by a different
  person; checks (like the fraud check) may be done by anyone eligible;
* a claim lasts ``reviews.claim_minutes`` at most, then anyone eligible may
  take it (the panel releases it sooner, when its reviewer closes the tab);
* approve opens the next pass; approving the last one approves the project and
  pays it, using the hours and quality score of the latest pass (first/second)
  that approved it;
* "changes" or "reject" ends the round at once (remaining passes are skipped);
* every decision pays the reviewer (``reviewer_pay``), events included.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django_fsm import TransitionNotAllowed

from apps.audit.services import REVIEW_DECIDED, record_audit
from apps.integrations.github import GitHubError, parse_repo_url
from apps.ledger import services as ledger
from apps.ledger.payouts import clamp_quality
from apps.projects.models import Project, ProjectState
from apps.reviewing.models import Decision, PassStatus, ReviewDraft, ReviewPass
from apps.reviews.models import Review, ReviewStatus


def review_stage_keys() -> tuple[str, ...]:
    """Stages that approve with hours and a quality score."""
    return settings.YSWS.reviews.keys_of_kind("review")


@dataclass
class PipelineError(Exception):
    code: str
    message: str
    status: int = 409
    field: str = ""


def claim_ttl() -> dt.timedelta:
    return dt.timedelta(minutes=settings.YSWS.reviews.claim_minutes)


def claim_expired(review_pass: ReviewPass, now=None) -> bool:
    if review_pass.status != PassStatus.CLAIMED or review_pass.claimed_at is None:
        return False
    return (now or timezone.now()) - review_pass.claimed_at >= claim_ttl()


def start_round(project: Project, review: Review) -> list[ReviewPass]:
    """Create this round's passes and open the first. Caller holds the project lock."""
    now = timezone.now()
    passes = []
    for position, stage in enumerate(settings.YSWS.reviews.stages):
        passes.append(
            ReviewPass.objects.create(
                project=project,
                round=review.version,
                stage=stage,
                position=position,
                status=PassStatus.OPEN if position == 0 else PassStatus.WAITING,
                opened_at=now if position == 0 else None,
            )
        )
    return passes


@dataclass(frozen=True, slots=True)
class ReviewerContext:
    """What eligibility needs to know about one reviewer, read once: the
    repositories they shipped and the review-stage passes they did or hold
    (``(project_id, round) -> pass ids``)."""

    own_repos: frozenset[tuple[str, str]]
    reviewed: dict[tuple[int, int], set[int]]


def _repo_key(url: str) -> tuple[str, str] | None:
    """``(owner, repo)`` of a GitHub repository URL, lower-cased; None if not one."""
    try:
        ref = parse_repo_url(url)
    except GitHubError:
        return None
    return ref.owner.lower(), ref.repo.lower()


def reviewer_context(reviewer, project_ids=None) -> ReviewerContext:
    urls = (
        Project.objects.filter(user=reviewer)
        .exclude(repo_url="")
        .values_list("repo_url", flat=True)
    )
    passes = ReviewPass.objects.filter(reviewer=reviewer, stage__in=review_stage_keys()).exclude(
        status=PassStatus.SKIPPED
    )
    if project_ids is not None:
        passes = passes.filter(project_id__in=project_ids)
    reviewed: dict[tuple[int, int], set[int]] = {}
    for pk, project_id, round_ in passes.values_list("pk", "project_id", "round"):
        reviewed.setdefault((project_id, round_), set()).add(pk)
    return ReviewerContext(
        own_repos=frozenset(k for k in map(_repo_key, urls) if k), reviewed=reviewed
    )


def ineligible_reason(
    review_pass: ReviewPass, reviewer, context: ReviewerContext | None = None
) -> str:
    """Why ``reviewer`` may not take this pass ("" if they may). Pass a
    ``reviewer_context`` when checking many passes, to read it only once."""
    ctx = context or reviewer_context(reviewer, [review_pass.project_id])
    project = review_pass.project
    if project.user_id == reviewer.pk or _repo_key(project.repo_url) in ctx.own_repos:
        return "You can't review your own project."
    spec = settings.YSWS.reviews.stage(review_pass.stage)
    if spec is not None and spec.admins_only and not getattr(reviewer, "is_admin_role", False):
        return f"Only admins do the {spec.label.lower()}."
    # Each review stage of a round needs a different reviewer.
    others = ctx.reviewed.get((review_pass.project_id, review_pass.round), set()) - {review_pass.pk}
    if spec is not None and spec.kind == "review" and others:
        return (
            "You already reviewed this project in this round; "
            "each review stage needs a different reviewer."
        )
    return ""


def queue_for(reviewer, *, stage: str | None = None):
    """Passes this reviewer could work on now, plus the ones they hold."""
    now = timezone.now()
    expired_before = now - claim_ttl()
    qs = (
        ReviewPass.objects.select_related("project", "project__user", "reviewer")
        .filter(project__state=ProjectState.IN_REVIEW)
        .filter(
            Q(status=PassStatus.OPEN)
            | Q(status=PassStatus.CLAIMED, claimed_at__lte=expired_before)
            | Q(status=PassStatus.CLAIMED, reviewer=reviewer)
        )
        .exclude(project__user=reviewer)
        .order_by("opened_at", "id")
    )
    if stage:
        qs = qs.filter(stage=stage)
    passes = list(qs)
    ctx = reviewer_context(reviewer, {p.project_id for p in passes})
    return [
        p for p in passes if p.reviewer_id == reviewer.pk or not ineligible_reason(p, reviewer, ctx)
    ]


def _lock(pass_id: int) -> ReviewPass:
    review_pass = (
        ReviewPass.objects.select_for_update()
        .select_related("project", "project__user")
        .filter(pk=pass_id)
        .first()
    )
    if review_pass is None:
        raise PipelineError("not_found", "That review doesn't exist.", 404)
    return review_pass


def claim(pass_id: int, reviewer) -> ReviewPass:
    with transaction.atomic():
        review_pass = _lock(pass_id)
        if review_pass.status == PassStatus.CLAIMED and review_pass.reviewer_id == reviewer.pk:
            return review_pass
        if review_pass.status != PassStatus.OPEN and not claim_expired(review_pass):
            raise PipelineError("not_open", "Someone else is on this one, or it's not open yet.")
        if reason := ineligible_reason(review_pass, reviewer):
            raise PipelineError("not_eligible", reason, 403)
        review_pass.status = PassStatus.CLAIMED
        review_pass.reviewer = reviewer
        review_pass.claimed_at = timezone.now()
        review_pass.save(update_fields=["status", "reviewer", "claimed_at"])
    return review_pass


def release(pass_id: int, reviewer) -> ReviewPass:
    with transaction.atomic():
        review_pass = _lock(pass_id)
        if review_pass.status != PassStatus.CLAIMED or review_pass.reviewer_id != reviewer.pk:
            raise PipelineError("not_yours", "You don't hold this review.")
        review_pass.status = PassStatus.OPEN
        review_pass.reviewer = None
        review_pass.claimed_at = None
        review_pass.save(update_fields=["status", "reviewer", "claimed_at"])
    return review_pass


def _clean_decision(review_pass: ReviewPass, data: dict) -> tuple[str, int | None, Decimal | None]:
    decision = str(data.get("decision") or "")
    if decision not in Decision.values:
        raise PipelineError(
            "invalid", "decision must be approve, changes or reject.", 400, "decision"
        )
    is_check = review_pass.kind == "check"
    if is_check and decision == Decision.CHANGES:
        raise PipelineError(
            "invalid",
            f"A {review_pass.get_stage_display().lower()} clears (approve) or rejects.",
            400,
            "decision",
        )
    if decision != Decision.APPROVE or is_check:
        return decision, None, None

    logged = review_pass.project.total_seconds or 0
    raw_seconds = data.get("approved_seconds")
    if raw_seconds in (None, ""):
        seconds = logged
    else:
        try:
            seconds = int(raw_seconds)
        except (TypeError, ValueError):
            raise PipelineError(
                "invalid", "approved_seconds must be a whole number.", 400, "approved_seconds"
            ) from None
    if seconds <= 0 or seconds > logged:
        raise PipelineError(
            "invalid",
            f"approved_seconds must be between 1 and the {logged} seconds logged.",
            400,
            "approved_seconds",
        )

    quality = None
    q = settings.YSWS.multipliers.quality
    if q.enabled:
        raw_quality = data.get("quality")
        try:
            quality = Decimal(str(raw_quality)) if raw_quality not in (None, "") else None
        except InvalidOperation:
            raise PipelineError("invalid", "quality must be a number.", 400, "quality") from None
        if quality is not None and not quality.is_finite():
            raise PipelineError("invalid", "quality must be a number.", 400, "quality")
        if quality is not None and not (Decimal(str(q.min)) <= quality <= Decimal(str(q.max))):
            raise PipelineError(
                "invalid", f"quality must be between {q.min:g} and {q.max:g}.", 400, "quality"
            )
        quality = clamp_quality(quality)
    return decision, seconds, quality


def decide(pass_id: int, reviewer, data: dict, *, request=None) -> ReviewPass:
    with transaction.atomic():
        review_pass = _lock(pass_id)
        project = Project.objects.select_for_update().get(pk=review_pass.project_id)
        if review_pass.status != PassStatus.CLAIMED or review_pass.reviewer_id != reviewer.pk:
            raise PipelineError("not_yours", "Claim this review before deciding it.")
        # Checked again here, not only at claim time.
        if reason := ineligible_reason(review_pass, reviewer):
            raise PipelineError("not_eligible", reason, 403)
        if project.state != ProjectState.IN_REVIEW:
            raise PipelineError("not_in_review", "This project isn't in review anymore.")
        decision, seconds, quality = _clean_decision(review_pass, data)

        now = timezone.now()
        review_pass.status = PassStatus.DONE
        review_pass.decision = decision
        review_pass.notes = str(data.get("notes") or "")[:5000]
        review_pass.approved_seconds = seconds
        review_pass.quality = quality
        review_pass.decided_at = now
        review_pass.save()
        ReviewDraft.objects.filter(review_pass=review_pass).delete()
        ledger.pay_reviewer(
            reviewer=reviewer,
            review_pass_id=review_pass.pk,
            project_name=project.name,
            at=now,
        )

        round_passes = ReviewPass.objects.select_for_update().filter(
            project=project, round=review_pass.round
        )
        if decision == Decision.APPROVE:
            upcoming = round_passes.filter(status=PassStatus.WAITING).order_by("position").first()
            if upcoming is not None:
                upcoming.status = PassStatus.OPEN
                upcoming.opened_at = now
                upcoming.save(update_fields=["status", "opened_at"])
            else:
                _finish(
                    project,
                    round_passes,
                    ReviewStatus.APPROVED,
                    now,
                    actor=reviewer,
                    request=request,
                )
        else:
            round_passes.filter(status__in=[PassStatus.WAITING, PassStatus.OPEN]).update(
                status=PassStatus.SKIPPED
            )
            status = ReviewStatus.CHANGES if decision == Decision.CHANGES else ReviewStatus.REJECTED
            _finish(
                project,
                round_passes,
                status,
                now,
                actor=reviewer,
                request=request,
                notes=review_pass.notes,
            )
    return review_pass


def _finish(
    project, round_passes, status, now, *, actor=None, request=None, notes: str = ""
) -> None:
    review = Review.objects.select_for_update().get(project=project)
    review.status = status
    review.decided_at = now
    if status == ReviewStatus.REJECTED:
        review.last_rejected_at = now
    review.last_event = f"own.{status}"
    transition = {
        ReviewStatus.APPROVED: "approve",
        ReviewStatus.CHANGES: "request_changes",
        ReviewStatus.REJECTED: "reject",
    }[status]
    try:
        getattr(project, transition)()
    except TransitionNotAllowed:
        raise PipelineError("invalid_state", "This project can't be decided right now.") from None
    if notes:
        project.reviewer_notes = notes[:5000]

    if status == ReviewStatus.APPROVED:
        final = (
            round_passes.filter(stage__in=review_stage_keys(), decision=Decision.APPROVE)
            .order_by("-decided_at", "-position")
            .first()
        )
        seconds = final.approved_seconds if final else project.total_seconds or 0
        review.approved_seconds = seconds
        review.save()
        ledger.credit_ship(
            user=project.user,
            project=project,
            seconds=seconds or 0,
            quality=final.quality if final else None,
            at=now,
        )
        project.reviewer_notes = "\n\n".join(
            p.notes for p in round_passes.order_by("position") if p.notes
        )[:5000]
    else:
        review.save()
    project.save(update_fields=["state", "reviewer_notes", "updated_at"])
    record_audit(
        REVIEW_DECIDED,
        actor=actor,
        request=request,
        target=project,
        metadata={"pipeline": "own", "status": str(status), "round": review.version},
    )


# -- drafts -------------------------------------------------------------------------

DRAFT_FIELDS = {"hours": 20, "quality": 20, "notes": 5000}


def draft_ttl() -> dt.timedelta | None:
    minutes = settings.YSWS.reviews.draft_minutes
    return dt.timedelta(minutes=minutes) if minutes else None


def get_draft(pass_id: int, reviewer) -> ReviewDraft | None:
    ttl = draft_ttl()
    draft = ReviewDraft.objects.filter(review_pass_id=pass_id, reviewer=reviewer).first()
    if draft is None or ttl is None:
        return None
    if timezone.now() - draft.updated_at > ttl:
        draft.delete()
        return None
    return draft


def save_draft(pass_id: int, reviewer, data: dict) -> ReviewDraft:
    if draft_ttl() is None:
        raise PipelineError("drafts_off", "This program doesn't keep drafts.", 404)
    review_pass = ReviewPass.objects.filter(pk=pass_id).first()
    if review_pass is None:
        raise PipelineError("not_found", "That review doesn't exist.", 404)
    if review_pass.status != PassStatus.CLAIMED or review_pass.reviewer_id != reviewer.pk:
        raise PipelineError("not_yours", "Claim this review to keep a draft of it.")
    if not isinstance(data, dict):
        raise PipelineError("invalid", "A draft is an object.", 400)
    clean = {}
    for key, limit in DRAFT_FIELDS.items():
        value = data.get(key)
        if value is None:
            continue
        text = str(value)
        if len(text) > limit:
            raise PipelineError("invalid", f"{key} is too long.", 400, key)
        clean[key] = text
    draft, _ = ReviewDraft.objects.update_or_create(
        review_pass=review_pass,
        reviewer=reviewer,
        defaults={"data": clean, "updated_at": timezone.now()},
    )
    return draft
