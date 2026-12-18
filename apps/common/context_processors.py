"""Template context shared by every page."""

from __future__ import annotations

from django.conf import settings


def program(request):
    """``{{ program.name }}``, ``{{ program.currency_symbol }}`` and friends."""
    return {"program": settings.PROGRAM, "currency_per_hour": settings.CURRENCY_PER_HOUR}
