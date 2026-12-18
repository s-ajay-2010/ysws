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
    created_at = models.DateTimeField(default=timezone.now)
    last_login_at = models.DateTimeField(default=timezone.now)

    def __str__(self) -> str:
        return self.name or self.email or self.hca_sub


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

    class Meta:
        ordering = ("-created_at", "-id")

    def __str__(self) -> str:
        return f"{self.program_name} ({self.kind})"
