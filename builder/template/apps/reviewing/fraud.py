"""Automatic fraud flags, raised when a project ships for its own review.

They never decide anything: they're shown to whoever does the fraud check (and
the other passes) so a suspicious ship gets a closer look. Thresholds come
from ``fraud`` in ysws.json.
"""

from __future__ import annotations

from django.conf import settings
from django.utils import timezone

from apps.hackatime.models import HackatimeAccount
from apps.projects.models import Project

UNTRUSTED_LEVELS = {"red", "yellow"}


def compute_flags(project: Project) -> list[dict]:
    rules = settings.YSWS.fraud
    flags: list[dict] = []
    hours = (project.total_seconds or 0) / 3600

    days = max((timezone.now() - project.created_at).total_seconds() / 86400, 1.0)
    if hours / days > rules.max_hours_per_day:
        flags.append(
            {
                "code": "hours_per_day",
                "message": f"{hours:.1f} h logged over {days:.1f} days "
                f"(over {rules.max_hours_per_day:g} h a day).",
            }
        )

    if project.source_files and hours / project.source_files > rules.max_hours_per_source_file:
        flags.append(
            {
                "code": "hours_per_file",
                "message": f"{hours:.1f} h for {project.source_files} source files "
                f"(over {rules.max_hours_per_source_file:g} h per file).",
            }
        )

    if rules.flag_untrusted_hackatime:
        account = HackatimeAccount.objects.filter(user=project.user).first()
        level = (account.trust_level if account else "").lower()
        if level in UNTRUSTED_LEVELS:
            flags.append(
                {
                    "code": "hackatime_trust",
                    "message": f"Hackatime trust level is {level}.",
                }
            )

    if rules.flag_shared_repos and project.repo_url:
        shared = (
            Project.objects.filter(repo_url__iexact=project.repo_url)
            .exclude(user=project.user)
            .exists()
        )
        if shared:
            flags.append(
                {
                    "code": "shared_repo",
                    "message": "Another participant shipped the same repository.",
                }
            )

    if project.check_status == "inconclusive":
        flags.append(
            {
                "code": "check_inconclusive",
                "message": "The automatic project check couldn't finish (e.g. GitHub unreachable).",
            }
        )
    return flags
