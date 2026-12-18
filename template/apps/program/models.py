"""The program's own settings, as entered by its organizers in the setup console.

One row (``pk=1``). Anything not stored here falls back to the environment, so
a deployment configured entirely by env vars keeps working, and an organizer
can override any part of it from ``/app/setup`` without a redeploy.

Non-secret values live in ``values`` (JSON); credentials live in ``secret_blob``,
a JSON object encrypted at rest with ``FIELD_ENCRYPTION_KEYS``.
"""

from __future__ import annotations

import json

from django.conf import settings
from django.db import models

from apps.common.fields import EncryptedTextField

SINGLETON_ID = 1


class ProgramConfig(models.Model):
    values = models.JSONField(default=dict, blank=True)
    secret_blob = EncryptedTextField(blank=True, default="")
    setup_code_hash = models.CharField(max_length=256, blank=True, default="")
    admin_claimed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        verbose_name = "program configuration"
        verbose_name_plural = "program configuration"

    def __str__(self) -> str:
        return "Program configuration"

    @property
    def secrets(self) -> dict[str, str]:
        if not self.secret_blob:
            return {}
        try:
            data = json.loads(self.secret_blob)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    @secrets.setter
    def secrets(self, data: dict[str, str]) -> None:
        self.secret_blob = json.dumps(data) if data else ""

    @classmethod
    def load(cls) -> ProgramConfig:
        """The row, created on first write. Reads should use ``apps.program.conf``."""
        obj, _ = cls.objects.get_or_create(pk=SINGLETON_ID)
        return obj
