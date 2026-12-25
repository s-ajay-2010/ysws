"""How much a ship or a review pays, with every multiplier the program uses.

A ship pays ``approved hours x CURRENCY_PER_HOUR``, then multiplied by:

* the reviewer's quality score (own reviews, when enabled),
* the first-ship bonus (the participant's first approved project),
* the streak bonus (``1 + step x approved ships in a row before this one``,
  capped; a rejection resets it),
* every payout event running at the time (their ``ship_multiplier``).

A review pays ``reviewer_pay.per_review``, multiplied by the events' own
``reviewer_multiplier``. The parts are kept on the ledger row so anyone can
see why a credit is what it is.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.utils import timezone

from apps.ledger.models import LedgerEntry, PayoutEvent
from apps.program.conf import live


@dataclass(frozen=True, slots=True)
class Payout:
    amount: int
    seconds: int
    base: int
    multiplier: Decimal
    parts: list[dict] = field(default_factory=list)

    def details(self) -> dict:
        return {"base": self.base, "parts": self.parts}


def _round(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def active_events(at=None) -> list[PayoutEvent]:
    if not settings.YSWS.multipliers.events:
        return []
    at = at or timezone.now()
    return list(PayoutEvent.objects.filter(is_active=True, starts_at__lte=at, ends_at__gt=at))


def clamp_quality(value) -> Decimal:
    q = settings.YSWS.multipliers.quality
    if value is None:
        value = q.default
    return min(max(Decimal(str(value)), Decimal(str(q.min))), Decimal(str(q.max)))


def approved_streak(user, *, exclude_project=None) -> int:
    """Approved ships since the participant's latest rejection.

    The rejection time comes from Review.last_rejected_at, which re-shipping a
    rejected project doesn't clear, so a resubmission can't hide a rejection.
    """
    from django.db.models import Max

    from apps.reviews.models import Review, ReviewStatus

    reviews = Review.objects.filter(project__user=user)
    if exclude_project is not None:
        reviews = reviews.exclude(project=exclude_project)
    last_rejected = reviews.aggregate(at=Max("last_rejected_at"))["at"]
    approved = reviews.filter(status=ReviewStatus.APPROVED, decided_at__isnull=False)
    if last_rejected is not None:
        approved = approved.filter(decided_at__gt=last_rejected)
    return approved.count()


def ship_payout(*, user, project, seconds: int, quality=None, at=None) -> Payout:
    """Run the program's payout blocks (``payouts.blocks``) in order.

    Multiplier blocks scale the running amount; a bonus adds to it; a cap
    clamps it. Each step that changed something is kept in ``parts``.
    """
    cap = live.MAX_HOURS_PER_PROJECT
    approved = min(seconds, cap * 3600) if cap else seconds
    base = Decimal(approved) / Decimal(3600) * Decimal(live.CURRENCY_PER_HOUR)
    spec = settings.YSWS
    m = spec.multipliers
    first_ship = not LedgerEntry.objects.filter(user=user, kind=LedgerEntry.Kind.SHIP).exists()
    amount = base
    multiplier = Decimal(1)
    parts: list[dict] = []

    def scale(name: str, factor) -> None:
        nonlocal amount, multiplier
        factor = Decimal(str(factor))
        amount *= factor
        multiplier *= factor
        parts.append({"name": name, "multiplier": float(factor)})

    for block in spec.payout_blocks:
        if block.type == "quality" and m.quality.enabled:
            scale("Quality score", clamp_quality(quality))
        elif block.type == "first_ship" and m.first_ship.enabled and first_ship:
            scale("First ship", m.first_ship.multiplier)
        elif block.type == "streak" and m.streak.enabled:
            streak = approved_streak(user, exclude_project=project)
            if streak:
                scale(
                    f"Streak of {streak}", round(min(1 + m.streak.step * streak, m.streak.max), 4)
                )
        elif block.type == "events":
            for event in active_events(at):
                if event.ship_multiplier != 1:
                    scale(event.name, event.ship_multiplier)
        elif block.type == "bonus" and (block.when == "always" or first_ship):
            amount += Decimal(block.amount)
            parts.append({"name": block.label, "add": block.amount})
        elif block.type == "cap" and amount > block.max:
            amount = Decimal(block.max)
            parts.append({"name": block.label, "cap": block.max})

    return Payout(
        amount=_round(amount),
        seconds=approved,
        base=_round(base),
        multiplier=multiplier.quantize(Decimal("0.0001")),
        parts=parts,
    )


def reviewer_payout(at=None) -> Payout:
    pay = settings.YSWS.reviewer_pay
    if not pay.enabled or pay.per_review <= 0:
        return Payout(amount=0, seconds=0, base=0, multiplier=Decimal(1))
    parts = [
        {"name": e.name, "multiplier": float(e.reviewer_multiplier)}
        for e in active_events(at)
        if e.reviewer_multiplier != 1
    ]
    multiplier = Decimal(1)
    for part in parts:
        multiplier *= Decimal(str(part["multiplier"]))
    return Payout(
        amount=_round(Decimal(pay.per_review) * multiplier),
        seconds=0,
        base=pay.per_review,
        multiplier=multiplier.quantize(Decimal("0.0001")),
        parts=parts,
    )
