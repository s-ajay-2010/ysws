"""Keep the live config cache honest and let configured frontends call the API."""

from __future__ import annotations

from corsheaders.signals import check_request_enabled
from django.db.models.signals import post_delete, post_save

from apps.program import conf
from apps.program.models import ProgramConfig


def _invalidate(**_kwargs) -> None:
    conf.invalidate()


post_save.connect(_invalidate, sender=ProgramConfig, dispatch_uid="program-config-saved")
post_delete.connect(_invalidate, sender=ProgramConfig, dispatch_uid="program-config-deleted")


def _cors_from_setup(sender, request, **kwargs) -> bool:
    origin = request.headers.get("Origin", "")
    return bool(origin) and origin in conf.live.FRONTEND_ORIGINS


check_request_enabled.connect(_cors_from_setup, dispatch_uid="program-config-cors")
