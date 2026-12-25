"""Project services.

``run_project_check`` is the only place that decides whether a project meets the
program's rules: it gathers the language data (GitHub byte counts first,
Hackatime seconds as a fallback), runs the pure check engine and stores the
outcome on the project.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.hackatime.client import HackatimeError, fetch_stats
from apps.hackatime.models import HackatimeAccount
from apps.integrations.github import GitHubClient, GitHubError, parse_repo_url
from apps.program.conf import live
from apps.projects.checks import CheckInput, CheckResult, CheckRules, evaluate, load_extra_checks
from apps.projects.models import HackatimeLink, Project, ProjectState

logger = logging.getLogger(__name__)


class CheckSource(StrEnum):
    GITHUB = "github"
    HACKATIME = "hackatime"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class CheckOutcome:
    result: CheckResult
    source: CheckSource
    github_error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "status": self.result.status.value,
            "source": self.source.value,
            "reasons": self.result.reasons,
            "metrics": self.result.metrics,
        }
        if self.github_error:
            payload["github_error"] = self.github_error
        return payload


def _from_github(project: Project) -> tuple[dict[str, int], list[str], str | None]:
    """Repository language bytes and blob paths, or the reason they are missing."""
    if not project.repo_url:
        return {}, [], None
    try:
        ref = parse_repo_url(project.repo_url)
        client = GitHubClient()
        client.require_public(ref)
        return client.get_languages(ref), client.get_tree(ref), None
    except GitHubError as exc:
        logger.warning("github check failed: project=%s code=%s", project.pk, exc.code)
        return {}, [], exc.code


def _from_hackatime(project: Project) -> tuple[dict[str, float], int | None]:
    """Language seconds and coding time of the project's linked Hackatime projects.

    Only time logged on or after ``HACKATIME_START_DATE`` counts.
    """
    names = list(project.hackatime_links.values_list("name", flat=True))
    if not names:
        return {}, None
    account = HackatimeAccount.objects.filter(user=project.user).first()
    if account is None or not account.access_token or not account.hackatime_user_id:
        return {}, None
    try:
        stats = fetch_stats(
            account.access_token,
            account.hackatime_user_id,
            projects=names,
            since=live.HACKATIME_START_DATE,
        )
    except HackatimeError as exc:
        logger.warning("hackatime check failed: project=%s code=%s", project.pk, exc.code)
        return {}, None
    return stats.languages, stats.total_seconds


def run_project_check(project: Project) -> CheckOutcome:
    """Check ``project`` against the program's rules and store the verdict."""
    github_languages, paths, github_error = _from_github(project)
    hackatime_languages, total_seconds = _from_hackatime(project)

    if github_languages:
        source = CheckSource.GITHUB
    elif hackatime_languages:
        source = CheckSource.HACKATIME
    else:
        source = CheckSource.NONE

    result = evaluate(
        CheckInput(
            languages=github_languages or hackatime_languages,
            file_paths=paths or None,
            total_seconds=total_seconds,
            project=project,
        ),
        CheckRules.from_settings(),
        load_extra_checks(settings.PROJECT_CHECKS),
    )

    project.check_status = result.status.value
    project.check_reasons = list(result.reasons)
    project.language_ratio = result.metrics.get("language_ratio")
    project.source_files = result.metrics.get("source_files")
    project.total_files = result.metrics.get("total_files")
    if total_seconds is not None:
        project.total_seconds = total_seconds
    project.last_checked_at = timezone.now()
    project.save(
        update_fields=[
            "check_status",
            "check_reasons",
            "language_ratio",
            "source_files",
            "total_files",
            "total_seconds",
            "last_checked_at",
            "updated_at",
        ]
    )
    return CheckOutcome(result=result, source=source, github_error=github_error)


# Links can change only while the project can still be (re)shipped.
EDITABLE_STATES = {ProjectState.DRAFT, ProjectState.NEEDS_CHECKPOINT, ProjectState.REJECTED}


def is_editable(project: Project) -> bool:
    """Whether the owner may still change ``project`` or ship it again.

    Not while the reviewers have it or after approval, and never once it was
    paid: its Hackatime links stand for hours that were already credited, so
    freeing them would let the same hours be shipped twice.
    """
    return project.state in EDITABLE_STATES and not project.ledger_entries.exists()


class HackatimeLinkError(Exception):
    """The chosen Hackatime projects cannot be linked; ``message`` is user-facing."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def set_hackatime_projects(project: Project, names: list[str]) -> None:
    """Link exactly ``names`` (Hackatime project names) to ``project``.

    At least one is required, and none may already belong to another of the
    owner's projects. The caller is expected to have checked the names against
    the owner's Hackatime project list.
    """
    wanted = sorted({name.strip() for name in names if name and name.strip()})
    if not wanted:
        raise HackatimeLinkError("Pick at least one Hackatime project.")
    # The project check sends these names to Hackatime joined by commas, so a name
    # with a comma would count other projects' time too.
    with_comma = [name for name in wanted if "," in name]
    if with_comma:
        raise HackatimeLinkError(
            f'"{with_comma[0]}" has a comma in its name, which Hackatime can\'t filter on. '
            "Rename the project in Hackatime, then pick it again."
        )
    if not is_editable(project):
        raise HackatimeLinkError("Hackatime projects can't change once the project is shipped.")

    taken = dict(
        HackatimeLink.objects.filter(user=project.user, name__in=wanted)
        .exclude(project=project)
        .values_list("name", "project__name")
    )
    if taken:
        name, other = next(iter(sorted(taken.items())))
        raise HackatimeLinkError(f'"{name}" is already linked to your project "{other}".')

    try:
        with transaction.atomic():
            # The same row lock submit_project holds: links can't change while
            # a submission is being built, and a project shipped meanwhile is
            # refused here.
            locked = Project.objects.select_for_update().get(pk=project.pk)
            if not is_editable(locked):
                raise HackatimeLinkError(
                    "Hackatime projects can't change once the project is shipped."
                )
            project.hackatime_links.exclude(name__in=wanted).delete()
            have = set(project.hackatime_links.values_list("name", flat=True))
            for name in wanted:
                if name not in have:
                    HackatimeLink.objects.create(project=project, user=project.user, name=name)
    except IntegrityError as exc:
        # Another request linked one of these to a different project meanwhile.
        raise HackatimeLinkError(
            "One of those Hackatime projects was just linked elsewhere. Reload and try again."
        ) from exc
