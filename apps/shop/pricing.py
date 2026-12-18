"""Prices in currency and the hours of work they stand for."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings


def hours_for_price(price: int) -> Decimal:
    """Hours of work ``price`` currency are worth, to the cent."""
    per_hour = Decimal(settings.CURRENCY_PER_HOUR or 1)
    return (Decimal(price) / per_hour).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
