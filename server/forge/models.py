"""Builder accounts (one per Hack Club Auth identity) and what they generated."""

from __future__ import annotations

from django.db import models
from django.utils import timezone


class Account(models.Model):
    hca_sub = models.CharField(max_length=191, unique=True)
    email = models.EmailField(blank=True, default="")
    name = models.CharField(max_length=200, blank=True, default="")
    slack_id = models.CharField(max_length=64, blank=True, default="")
    verification_status = models.CharField(max_length=32, blank=True, default="")
    picture = models.URLField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)
    last_login_at = models.DateTimeField(default=timezone.now)
    # Set by a builder admin. A banned account can't sign in or use the API.
    is_banned = models.BooleanField(default=False)
    banned_at = models.DateTimeField(null=True, blank=True)
    ban_reason = models.CharField(max_length=300, blank=True, default="")

    def __str__(self) -> str:
        return self.name or self.email or self.hca_sub

    @property
    def is_admin(self) -> bool:
        """Builder admins are listed by Hack Club Auth id in BUILDER_ADMINS."""
        from django.conf import settings

        return self.hca_sub in settings.BUILDER_ADMINS

    @property
    def avatar_url(self) -> str:
        """Hack Club Auth's picture, else the Slack one (via Cachet), else ""."""
        if self.picture.startswith("https://"):
            return self.picture
        from urllib.parse import quote

        from django.conf import settings

        if settings.CACHET_BASE_URL and self.slack_id:
            return f"{settings.CACHET_BASE_URL}/users/{quote(self.slack_id, safe='')}/r"
        return ""


class Generation(models.Model):
    """One backend an account generated: a GitHub repository or a download."""

    class Kind(models.TextChoices):
        GITHUB = "github", "GitHub repository"
        ZIP = "zip", "Download"

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="generations")
    kind = models.CharField(max_length=8, choices=Kind.choices)
    program_name = models.CharField(max_length=120)
    slug = models.CharField(max_length=63)
    repo_full_name = models.CharField(max_length=200, blank=True, default="")
    repo_url = models.URLField(blank=True, default="")
    files = models.PositiveIntegerField(default=0)
    blueprint = models.JSONField(default=dict)
    ysws = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    # Written into the generated backend (ysws-builder.json, the X-Built-With
    # header), so a running backend can be traced back to this row.
    build_id = models.CharField(max_length=32, blank=True, default="", db_index=True)

    class Meta:
        ordering = ("-created_at", "-id")

    def __str__(self) -> str:
        return f"{self.program_name} ({self.kind})"


class AnalysisUse(models.Model):
    """One review-platform doc analysis, for the per-account hourly limit."""

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="analyses")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["account", "created_at"], name="analysis_account_time")]


class Draft(models.Model):
    """The blueprint an account is working on, so it follows them between devices."""

    account = models.OneToOneField(Account, on_delete=models.CASCADE, related_name="draft")
    blueprint = models.JSONField(default=dict)
    updated_at = models.DateTimeField(default=timezone.now)


class AdminEvent(models.Model):
    """What a builder admin did (bans, unbans), kept for accountability."""

    actor = models.ForeignKey(
        Account, null=True, on_delete=models.SET_NULL, related_name="admin_actions"
    )
    action = models.CharField(max_length=32)
    target = models.ForeignKey(
        Account, null=True, on_delete=models.SET_NULL, related_name="admin_events"
    )
    detail = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ("-created_at", "-id")
