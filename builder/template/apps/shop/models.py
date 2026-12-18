"""Shop items and orders.

An order's money side lives in the ledger, never on the order: the order stores
what it was charged and refunded so the API can show it, while the balance
remains the sum of ledger rows. State changes go through the transitions below
and nowhere else.
"""

from __future__ import annotations

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from django_fsm import ConcurrentTransitionMixin, FSMField, transition

from apps.program.conf import live


class ShopItem(models.Model):
    """Something a teen can buy with currency."""

    name = models.CharField(max_length=120)
    description = models.TextField(blank=True, default="")
    price = models.PositiveIntegerField(
        validators=[MinValueValidator(1)], help_text="currency per unit (at least 1)."
    )
    hours_equivalent = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        default=0,
        help_text="Hours of work this item is worth (price / CURRENCY_PER_HOUR).",
    )
    stock = models.PositiveIntegerField(default=0)
    image = models.FileField(
        upload_to="shop/items/",
        blank=True,
        default="",
        help_text="Optional picture (PNG, JPEG, GIF or WebP). Validated by content.",
    )
    is_active = models.BooleanField(
        default=True, help_text="Inactive items stay visible to admins only."
    )
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("price", "id")
        verbose_name = "shop item"
        verbose_name_plural = "shop items"
        constraints = [
            models.CheckConstraint(condition=models.Q(price__gte=0), name="shop_item_price_ok"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.price} {live.PROGRAM.currency_symbol})"


class OrderState(models.TextChoices):
    PENDING = "pending", "Pending fulfillment"
    FULFILLED = "fulfilled", "Fulfilled"
    CANCELLED = "cancelled", "Cancelled"
    REFUNDED = "refunded", "Refunded"


class FulfillmentMethod(models.TextChoices):
    """How a fulfilled order reached the buyer."""

    HCB = "hcb", "HCB"
    PHYSICAL_HQ = "physical_hq", "Physical (HQ)"
    PHYSICAL_LOCAL = "physical_local", "Physical (local)"


class Order(ConcurrentTransitionMixin, models.Model):
    """A paid order. ``state`` only ever changes through the transitions below."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="shop_orders"
    )
    item = models.ForeignKey(ShopItem, on_delete=models.PROTECT, related_name="orders")
    quantity = models.PositiveIntegerField()
    unit_price = models.PositiveIntegerField(help_text="Price when the order was placed.")
    total_amount = models.PositiveIntegerField(help_text="currency charged for this order.")

    state = FSMField(
        max_length=16,
        choices=OrderState.choices,
        default=OrderState.PENDING,
        db_index=True,
        protected=True,
    )

    # Client supplied, unique per user: a retried request returns the first order.
    idempotency_key = models.CharField(max_length=64, blank=True, default="")

    refunded_amount = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    placed_at = models.DateTimeField(default=timezone.now, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    fulfilled_at = models.DateTimeField(null=True, blank=True)
    # How and by whom it was fulfilled. Blank on orders fulfilled before these
    # were recorded. ``fulfilled_by`` is the admin account that marked it, and
    # ``fulfilled_by_name`` its name at that moment (kept if the account is
    # renamed or removed). Neither can be typed in.
    fulfillment_method = models.CharField(
        max_length=16, choices=FulfillmentMethod.choices, blank=True, default=""
    )
    fulfilled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="fulfilled_orders",
    )
    fulfilled_by_name = models.CharField(max_length=150, blank=True, default="")
    cancelled_at = models.DateTimeField(null=True, blank=True, help_text="Cancelled at.")
    closed_at = models.DateTimeField(null=True, blank=True, help_text="Cancelled or refunded at.")

    class Meta:
        ordering = ("-id",)
        verbose_name = "order"
        verbose_name_plural = "orders"
        indexes = [models.Index(fields=["user", "state"])]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "idempotency_key"],
                condition=~models.Q(idempotency_key=""),
                name="shop_one_order_per_idempotency_key",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1), name="shop_order_quantity_ok"
            ),
        ]

    def __str__(self) -> str:
        return f"order {self.pk} ({self.quantity} x {self.item_id})"

    # -- state machine -------------------------------------------------------
    @transition(field=state, source=OrderState.PENDING, target=OrderState.FULFILLED)
    def fulfill(self) -> None:
        """The item went out to the buyer."""

    @transition(field=state, source=OrderState.PENDING, target=OrderState.CANCELLED)
    def cancel(self) -> None:
        """The buyer cancelled before fulfillment; currency go back."""

    @transition(
        field=state,
        source=[OrderState.PENDING, OrderState.FULFILLED],
        target=OrderState.REFUNDED,
    )
    def refund(self) -> None:
        """An admin refunded the order; the stock and the currency go back."""
