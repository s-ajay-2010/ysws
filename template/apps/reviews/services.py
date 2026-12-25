"""Ship flow and Ari decisions.

``submit_project`` runs the project check, hands a ready project to Ari and
records the submission; ``apply_ari_event`` turns a verified webhook into a
project state change and, on approval, one currency credit.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django_fsm import TransitionNotAllowed

from apps.audit.services import REVIEW_DECIDED, REVIEW_SUBMITTED, record_audit
from apps.ledger import services as ledger
from apps.program.conf import live
from apps.projects import fields as ship_fields
from apps.projects.checks import CheckStatus
from apps.projects.models import Project, ProjectState
from apps.projects.services import CheckOutcome, is_editable, run_project_check
from apps.reviewing.fraud import compute_flags
from apps.reviewing.services import start_round
from apps.reviews import ari
from apps.reviews.models import AriDelivery, Review, ReviewStatus

logger = logging.getLogger(__name__)

# Ari's own limits on the time it accepts for a project.
MAX_APPROVED_MINUTES = 60_000

DECISION_EVENTS = {
    "review.approved": ReviewStatus.APPROVED,
    "review.changes": ReviewStatus.CHANGES,
    "review.rejected": ReviewStatus.REJECTED,
}


class ReviewError(Exception):
    """A submission that cannot be sent, with a client-safe code."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        fields: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.fields = fields or []


@dataclass(frozen=True, slots=True)
class ShipResult:
    state: str
    review: Review | None
    check: CheckOutcome


@dataclass(frozen=True, slots=True)
class ApplyResult:
    handled: bool
    duplicate: bool = False
    reason: str = ""
    project_id: int | None = None


def _lock_project(project_id: int) -> Project | None:
    return Project.objects.select_for_update().select_related("user").filter(pk=project_id).first()


def _transition(project: Project, name: str) -> bool:
    """Run one declared transition; False when the current state forbids it."""
    try:
        getattr(project, name)()
    except TransitionNotAllowed:
        return False
    return True


def submission_problems(project: Project) -> list[str]:
    """What the project is still missing before Ari can review it."""
    problems = []
    if not project.repo_url:
        problems.append("repo_url")
    if not project.demo_url:
        problems.append("demo_url")
    if not project.user.email:
        problems.append("email")
    if not project.user.slack_id:
        problems.append("slack_id")
    if not project.hackatime_links.exists():
        problems.append("hackatime")
    elif not project.total_seconds:
        problems.append("hackatime_time")
    problems += [f"extra.{key}" for key in ship_fields.missing(project)]
    return problems


def build_payload(project: Project) -> dict[str, Any]:
    """The body Ari's ingest API expects for one project."""
    maker: dict[str, Any] = {
        "email": project.user.email or "",
        "name": project.user.display_name or project.user.email or f"user {project.user_id}",
        "slack_id": project.user.slack_id or "",
    }
    if project.total_seconds:
        maker["program_minutes"] = project.total_seconds // 60

    payload: dict[str, Any] = {
        "external_id": str(project.pk),
        "title": project.name,
        "description": project.description or project.name,
        "maker": maker,
        "repo_url": project.repo_url,
        "demo_url": project.demo_url,
        "track": live.PROGRAM.track,
        "meta": {"program": live.PROGRAM.name, "program_slug": live.PROGRAM.slug},
    }
    if ship_fields.fields():
        payload["meta"]["fields"] = ship_fields.describe(project)
    names = list(project.hackatime_links.values_list("name", flat=True))
    if names:
        payload["hackatime_projects"] = names
    return payload


def submit_project(project: Project, *, actor=None, request=None) -> ShipResult:
    """Check, then send ``project`` to Ari.

    A failed project check holds the project at ``needs_checkpoint`` instead of
    submitting it; a pass or an inconclusive check goes to Ari, where a reviewer
    decides. The alternative - rejecting automatically - is not ours to make.
    """
    # Before the check: its failure path moves the project back to
    # needs_checkpoint, which must never pull a project out of review (the
    # pending Ari decision would then pay a project its owner can still edit).
    if project.state == ProjectState.IN_REVIEW:
        raise ReviewError("already_in_review", "This project is already with the reviewers.")
    if not is_editable(project):
        raise ReviewError("invalid_state", "This project cannot be shipped right now.")
    if live.REQUIRE_VERIFICATION and not project.user.is_eligible:
        raise ReviewError(
            "not_verified",
            "Verify your Hack Club account before shipping: finish verification at "
            "auth.hackclub.com, then sign out and in again.",
            status=403,
        )
    outcome = run_project_check(project)

    if outcome.result.status is CheckStatus.FAIL:
        with transaction.atomic():
            locked = _lock_project(project.pk)
            if locked is not None and _transition(locked, "request_changes"):
                locked.save(update_fields=["state", "updated_at"])
        return ShipResult(
            state=locked.state if locked else project.state, review=None, check=outcome
        )

    project.refresh_from_db()
    problems = submission_problems(project)
    if problems:
        raise ReviewError(
            "incomplete_submission",
            "This project is missing something the reviewers need.",
            fields=problems,
        )

    with transaction.atomic():
        locked = _lock_project(project.pk)
        if locked is None:
            raise ReviewError("not_found", "This project no longer exists.", status=404)
        # Built under the row lock, so what Ari reviews matches what is stored
        # (Hackatime links change only under the same lock).
        payload = build_payload(locked)
        review = Review.objects.select_for_update().filter(project=locked).first()
        if review is not None and review.status == ReviewStatus.PENDING:
            raise ReviewError("already_in_review", "This project is already with the reviewers.")
        if not _transition(locked, "mark_submitted"):
            raise ReviewError("invalid_state", "This project cannot be shipped right now.")

        own = settings.YSWS.own_reviews
        if own:
            ari_id = ""
        else:
            # The row lock is held across the Ari call on purpose: a project has
            # one live submission, and Ari dedupes on external_id, so a reply
            # lost after Ari accepted it is recovered by shipping again.
            ari_id = ari.submit_ship(payload).id
        locked.save(update_fields=["state", "updated_at"])

        if review is None:
            review = Review(project=locked)
        else:
            review.version += 1
        review.ari_id = ari_id
        review.flags = compute_flags(locked) if own else []
        review.status = ReviewStatus.PENDING
        review.last_event = ""
        review.approved_seconds = None
        review.decided_at = None
        review.submitted_at = timezone.now()
        review.save()
        if own:
            start_round(locked, review)

        record_audit(
            REVIEW_SUBMITTED,
            actor=actor,
            request=request,
            target=locked,
            metadata={
                "ari_id": ari_id,
                "pipeline": "own" if own else "ari",
                "version": review.version,
                "check": outcome.result.status.value,
            },
        )
    return ShipResult(state=locked.state, review=review, check=outcome)


def _approved_minutes(payload: dict[str, Any]) -> int:
    review = payload.get("review")
    value = review.get("approved_minutes") if isinstance(review, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return 0
    return max(0, min(int(value), MAX_APPROVED_MINUTES))


def apply_ari_event(payload: dict[str, Any], *, delivery_id: str) -> ApplyResult:
    """Apply one verified webhook, exactly once per delivery id."""
    event = str(payload.get("event") or "")
    external_id = str(payload.get("external_id") or "")

    with transaction.atomic():
        _, created = AriDelivery.objects.get_or_create(
            delivery_id=delivery_id,
            defaults={"event": event[:64], "external_id": external_id[:64]},
        )
        if not created:
            return ApplyResult(handled=True, duplicate=True)

        project = _lock_project(int(external_id)) if external_id.isdigit() else None
        if project is None:
            logger.info(
                "ari webhook for an unknown project",
                extra={"external_id": external_id, "event": event},
            )
            return ApplyResult(handled=False, reason="unknown_project")

        review = Review.objects.select_for_update().filter(project=project).first()
        if review is None:
            logger.warning(
                "ari webhook for a project with no review", extra={"project": project.pk}
            )
            return ApplyResult(handled=False, reason="unknown_review", project_id=project.pk)

        status = DECISION_EVENTS.get(event)
        if status is None:
            logger.info("ari webhook event ignored", extra={"event": event, "project": project.pk})
            return ApplyResult(handled=False, reason="ignored_event", project_id=project.pk)

        if settings.YSWS.own_reviews or not review.ari_id:
            # Our own reviewers decide this submission; Ari never had it.
            logger.warning(
                "ari decision for a submission Ari does not hold; ignored",
                extra={"project": project.pk, "event": event},
            )
            return ApplyResult(handled=False, reason="not_an_ari_review", project_id=project.pk)
        if str(payload.get("id") or "") != review.ari_id:
            # A decision for an older submission arriving after a resubmission,
            # or one that does not say which submission it decides.
            return ApplyResult(handled=False, reason="stale_submission", project_id=project.pk)

        if project.state != ProjectState.IN_REVIEW:
            # Decisions only apply to a project waiting on the reviewers. A late
            # one must not pay a project that was sent back (it would stay
            # editable, so its hours could be shipped again) or rewrite the
            # review of a project that was already decided.
            logger.warning(
                "ari decision for a project not in review; ignored",
                extra={"project": project.pk, "state": project.state, "event": event},
            )
            return ApplyResult(handled=False, reason="invalid_state", project_id=project.pk)

        review.status = status
        review.last_event = event[:64]
        review.decided_at = timezone.now()
        if status is ReviewStatus.REJECTED:
            review.last_rejected_at = review.decided_at
        if status is ReviewStatus.APPROVED:
            seconds = _approved_minutes(payload) * 60
            if project.total_seconds is not None:
                # Never pay for more time than the project logged.
                seconds = min(seconds, max(0, project.total_seconds))
            review.approved_seconds = seconds
            _transition(project, "approve")
            ledger.credit_ship(user=project.user, project=project, seconds=seconds)
        elif status is ReviewStatus.CHANGES:
            _transition(project, "request_changes")
        else:
            _transition(project, "reject")

        project.save(update_fields=["state", "updated_at"])
        review.save()
        record_audit(
            REVIEW_DECIDED,
            target=project,
            metadata={"event": event, "ari_id": review.ari_id},
        )
    return ApplyResult(handled=True, project_id=project.pk)
