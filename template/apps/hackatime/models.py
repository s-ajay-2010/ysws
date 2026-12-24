"""Hackatime integration: encrypted OAuth token and identity snapshot."""

from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.common.fields import EncryptedTextField


class HackatimeAccount(models.Model):
    """A user's linked Hackatime account and its (encrypted) access token."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="hackatime_account",
    )
    hackatime_user_id = models.CharField(max_length=64, blank=True, default="")
    access_token = EncryptedTextField(blank=True, default="")
    scopes = models.CharField(max_length=256, blank=True, default="")
    github_username = models.CharField(max_length=128, blank=True, default="")
    slack_id = models.CharField(max_length=64, blank=True, default="")
    trust_level = models.CharField(max_length=32, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "hackatime account"
        constraints = [
            models.UniqueConstraint(
                fields=["hackatime_user_id"],
                condition=~models.Q(hackatime_user_id=""),
                name="hackatime_identity_linked_once",
            )
        ]

    def __str__(self) -> str:
        return f"hackatime:{self.hackatime_user_id or self.user_id}"

    @property
    def has_token(self) -> bool:
        return bool(self.access_token)
