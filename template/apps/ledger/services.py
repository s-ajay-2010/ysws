"""Ledger writers and the balance reader.

Every write names its idempotency key, so replaying a request is a no-op rather
than a second movement. Spending locks the user row first (see
:func:`apps.shop.services.create_order`), which serialises a person's charges
and keeps the balance from being spent twice.
"""

from __future__ import annotations

from django.db.models import Sum
from django.db.models.functions import Coalesce

from apps.ledger.models import LedgerEntry
from apps.ledger.payouts import reviewer_payout, ship_payout


def balance_for(user) -> int:
    """Sum a person's signed ledger rows: the only source of truth for a balance."""
    total = LedgerEntry.objects.filter(user=user).aggregate(total=Coalesce(Sum("amount"), 0))
    return int(total["total"] or 0)


def _create(*, user, kind, amount, reason, idempotency_key, seconds=0, project=None):
    entry, _ = LedgerEntry.objects.get_or_create(
        idempotency_key=idempotency_key,
        defaults={
            "user": user,
            "project": project,
            "kind": kind,
            "amount": amount,
            "seconds": seconds,
            "reason": reason[:200],
        },
    )
    return entry


def credit_ship(*, user, project, seconds: int, quality=None, at=None) -> LedgerEntry | None:
    """Record a project's approved time and the currency it pays.

    Idempotent: the (project, kind) constraint means a second approval of the
    same project returns the existing row instead of paying twice. No time
    approved means no credit and no row. Multipliers (quality score, first
    ship, streak, events) come from :mod:`apps.ledger.payouts`.
    """
    if seconds <= 0:
        return None
    existing = LedgerEntry.objects.filter(project=project, kind=LedgerEntry.Kind.SHIP).first()
    if existing is not None:
        return existing

    payout = ship_payout(user=user, project=project, seconds=seconds, quality=quality, at=at)
    if payout.amount <= 0:
        return None
    entry, _ = LedgerEntry.objects.get_or_create(
        project=project,
        kind=LedgerEntry.Kind.SHIP,
        defaults={
            "user": user,
            "seconds": payout.seconds,
            "amount": payout.amount,
            "multiplier": payout.multiplier,
            "details": payout.details(),
            "reason": f"Approved ship: {project.name}"[:200],
            "idempotency_key": f"ship:{project.pk}",
        },
    )
    return entry


def pay_reviewer(*, reviewer, review_pass_id: int, project_name: str, at=None):
    """Credit a reviewer for one completed review pass (once per pass)."""
    payout = reviewer_payout(at)
    if payout.amount <= 0:
        return None
    entry, _ = LedgerEntry.objects.get_or_create(
        idempotency_key=f"review-pass:{review_pass_id}",
        defaults={
            "user": reviewer,
            "kind": LedgerEntry.Kind.REVIEW_PAY,
            "amount": payout.amount,
            "multiplier": payout.multiplier,
            "details": payout.details(),
            "reason": f"Reviewed: {project_name}"[:200],
        },
    )
    return entry


def charge(*, user, amount: int, reason: str, idempotency_key: str) -> LedgerEntry:
    """Remove ``amount`` currency for a purchase."""
    if amount <= 0:
        raise ValueError("a charge must move a positive amount")
    return _create(
        user=user,
        kind=LedgerEntry.Kind.PURCHASE,
        amount=-amount,
        reason=reason,
        idempotency_key=idempotency_key,
    )


def refund(*, user, amount: int, reason: str, idempotency_key: str) -> LedgerEntry:
    """Give ``amount`` currency back for a cancelled or refunded order."""
    if amount <= 0:
        raise ValueError("a refund must move a positive amount")
    return _create(
        user=user,
        kind=LedgerEntry.Kind.REFUND,
        amount=amount,
        reason=reason,
        idempotency_key=idempotency_key,
    )


def adjust(*, user, amount: int, reason: str, idempotency_key: str) -> LedgerEntry:
    """Move ``amount`` currency (signed) by hand: an admin correction.

    The caller must hold the user's row lock if ``amount`` was derived from the
    current balance, so a concurrent order cannot slip in between.
    """
    if amount == 0:
        raise ValueError("an adjustment must move a non-zero amount")
    return _create(
        user=user,
        kind=LedgerEntry.Kind.ADJUSTMENT,
        amount=amount,
        reason=reason,
        idempotency_key=idempotency_key,
    )
