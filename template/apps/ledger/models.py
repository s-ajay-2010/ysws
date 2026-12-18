"""The currency ledger.

Rows are facts about what moved in or out of a balance, so they are
append-only: a correction is a new row (a refund, an adjustment), never an edit.

``amount`` is signed: a credit (an approved ship, a refund) is positive, a charge
(a shop order) is negative. A balance is always the sum of the column, which is
why there is no stored balance to drift out of step with the history.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.program.conf import live


class ImmutableLedgerEntry(RuntimeError):
    """Raised when code tries to change or delete a ledger row."""


class LedgerEntryQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise ImmutableLedgerEntry("ledger entries are append-only: update() is blocked")

    def delete(self):
        raise ImmutableLedgerEntry("ledger entries are append-only: delete() is blocked")


class LedgerEntry(models.Model):
    """One movement in a user's currency balance."""

    class Kind(models.TextChoices):
        SHIP = "ship", "Approved ship"
        PURCHASE = "purchase", "Shop purchase"
        REFUND = "refund", "Shop refund"
        ADJUSTMENT = "adjustment", "Admin adjustment"
        REVIEW_PAY = "review_pay", "Reviewer pay"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ledger_entries"
    )
    # RESTRICT, not SET_NULL: a paid project must not disappear while its credit
    # stays, or its Hackatime links (and hours) would be free to ship again.
    # Deleting the whole user still works, since their rows go in the same delete.
    project = models.ForeignKey(
        "projects.Project",
        null=True,
        blank=True,
        on_delete=models.RESTRICT,
        related_name="ledger_entries",
    )
    kind = models.CharField(max_length=16, choices=Kind.choices)
    seconds = models.PositiveIntegerField(
        default=0, help_text="Approved time behind a credit, after the per-project cap."
    )
    amount = models.IntegerField(help_text="Signed currency: positive credits, negative charges.")
    reason = models.CharField(max_length=200, blank=True, default="")
    # How a credit was worked out: the multiplier applied to the base amount and
    # each part of it (quality score, first-ship bonus, streak, events).
    multiplier = models.DecimalField(max_digits=8, decimal_places=4, default=1)
    details = models.JSONField(default=dict, blank=True)
    # One row per real-world event: a retried request cannot write twice.
    idempotency_key = models.CharField(max_length=64, unique=True, null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    objects = LedgerEntryQuerySet.as_manager()

    class Meta:
        ordering = ("-id",)
        verbose_name = "ledger entry"
        verbose_name_plural = "ledger entries"
        constraints = [
            # One ship credit per project, however many decisions arrive.
            models.UniqueConstraint(fields=["project", "kind"], name="ledger_one_credit_per_ship"),
            models.CheckConstraint(condition=~models.Q(amount=0), name="ledger_amount_nonzero"),
        ]

    def __str__(self) -> str:
        return f"{self.amount:+d} {live.PROGRAM.currency_symbol} to {self.user_id} ({self.kind})"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ImmutableLedgerEntry("ledger entries are append-only: cannot be modified")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableLedgerEntry("ledger entries are append-only: cannot be deleted")


class PayoutEvent(models.Model):
    """A limited-time multiplier: on ship payouts, reviewer pay, or both.

    Applies to credits made while it runs (approval time for ships, decision
    time for reviews). Overlapping events multiply.
    """

    name = models.CharField(max_length=120)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    ship_multiplier = models.DecimalField(max_digits=6, decimal_places=3, default=1)
    reviewer_multiplier = models.DecimalField(max_digits=6, decimal_places=3, default=1)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("starts_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ends_at__gt=models.F("starts_at")),
                name="payout_event_ends_after_start",
            ),
            models.CheckConstraint(
                condition=models.Q(ship_multiplier__gte=0, reviewer_multiplier__gte=0),
                name="payout_event_multipliers_ok",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.starts_at:%Y-%m-%d} to {self.ends_at:%Y-%m-%d})"
