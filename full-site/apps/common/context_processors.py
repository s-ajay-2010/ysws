"""Template context shared by every page."""

from __future__ import annotations

from apps.program.conf import live


def program(request):
    """``{{ program.name }}``, ``{{ program.currency_symbol }}`` and friends."""
    return {"program": live.PROGRAM, "currency_per_hour": live.CURRENCY_PER_HOUR}
