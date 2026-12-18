"""Shop use cases: place, fulfil, cancel and refund an order.

Every path is one transaction that locks the rows it touches. Placing an order
locks the buyer first, so two concurrent orders cannot both read the same
balance; the item is locked second, so stock cannot be oversold. The ledger call
is inside that transaction, so a failed order never leaves a charge behind.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django_fsm import TransitionNotAllowed

from apps.audit.services import (
    ORDER_CANCELLED,
    ORDER_FULFILLED,
    ORDER_PLACED,
    ORDER_REFUNDED,
    record_audit,
)
from apps.common.flags import SHOP_OPEN, flag_enabled
from apps.ledger import services as ledger
from apps.shop.models import FulfillmentMethod, Order, ShopItem

logger = logging.getLogger(__name__)

MAX_QUANTITY = 10
MAX_IDEMPOTENCY_KEY = 64


class ShopError(Exception):
    """A shop request that cannot proceed, with a client-safe code."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        fields: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.fields = fields or []


@dataclass(frozen=True, slots=True)
class OrderResult:
    order: Order
    created: bool


def shop_is_open() -> bool:
    """Both the static master switch and the runtime flag must agree."""
    return bool(settings.ENABLE_SHOP) and flag_enabled(SHOP_OPEN)


def _clean_key(raw: str | None) -> str:
    key = (raw or "").strip()
    if len(key) > MAX_IDEMPOTENCY_KEY:
        raise ShopError(
            "invalid_idempotency_key",
            f"Idempotency-Key must be at most {MAX_IDEMPOTENCY_KEY} characters.",
            status=400,
        )
    return key


def _transition(order: Order, name: str) -> bool:
    try:
        getattr(order, name)()
    except TransitionNotAllowed:
        return False
    return True


def _lock_order(order_id: int) -> Order | None:
    return (
        Order.objects.select_for_update().select_related("item", "user").filter(pk=order_id).first()
    )


def create_order(
    *,
    user,
    item_id: int,
    quantity: int,
    idempotency_key: str | None = None,
    request=None,
) -> OrderResult:
    """Charge the buyer and reserve stock, once per idempotency key."""
    if not shop_is_open():
        raise ShopError("shop_closed", "The shop is closed.", status=403)
    if quantity < 1 or quantity > MAX_QUANTITY:
        raise ShopError(
            "invalid_quantity",
            f"Quantity must be between 1 and {MAX_QUANTITY}.",
            status=400,
            fields=["quantity"],
        )
    key = _clean_key(idempotency_key)

    with transaction.atomic():
        # Lock the buyer: every spend in the system serialises on this row, so
        # the balance read below cannot be spent by a concurrent order.
        buyer = get_user_model().objects.select_for_update().get(pk=user.pk)
        if key:
            existing = Order.objects.filter(user=buyer, idempotency_key=key).first()
            if existing is not None:
                return OrderResult(order=existing, created=False)

        item = ShopItem.objects.select_for_update().filter(pk=item_id).first()
        if item is None:
            raise ShopError("not_found", "That item does not exist.", status=404)
        if not item.is_active or item.price < 1:
            # A free item can't be charged for (the ledger refuses a zero
            # charge), so it is treated as not for sale.
            raise ShopError("item_unavailable", "That item is no longer available.")
        if item.stock < quantity:
            raise ShopError("out_of_stock", "There is not enough stock for that quantity.")

        total = item.price * quantity
        if ledger.balance_for(buyer) < total:
            raise ShopError(
                "insufficient_balance",
                "You do not have enough currency for this order.",
                fields=["item_id", "quantity"],
            )

        order = Order.objects.create(
            user=buyer,
            item=item,
            quantity=quantity,
            unit_price=item.price,
            total_amount=total,
            idempotency_key=key,
        )
        item.stock -= quantity
        item.save(update_fields=["stock", "updated_at"])

        ledger.charge(
            user=buyer,
            amount=total,
            reason=f"Order #{order.pk}: {item.name}"[:200],
            idempotency_key=f"order:{order.pk}:charge",
        )
        record_audit(
            ORDER_PLACED,
            actor=buyer,
            request=request,
            target=order,
            metadata={"item": item.pk, "quantity": quantity, "amount": total},
        )
    return OrderResult(order=order, created=True)


def fulfillment_method(method: str, physical_from: str = "") -> FulfillmentMethod:
    """Map the two-level choice (HCB, or physical from HQ or local) to one value."""
    method = (method or "").strip().lower()
    physical_from = (physical_from or "").strip().lower()
    if method == "hcb":
        return FulfillmentMethod.HCB
    if method == "physical":
        if physical_from == "hq":
            return FulfillmentMethod.PHYSICAL_HQ
        if physical_from == "local":
            return FulfillmentMethod.PHYSICAL_LOCAL
        raise ShopError(
            "invalid_fulfillment",
            "Say whether a physical order goes out from HQ or locally.",
            status=400,
            fields=["physical_from"],
        )
    raise ShopError(
        "invalid_fulfillment",
        "Choose how the order is fulfilled: HCB or physical.",
        status=400,
        fields=["method"],
    )


def fulfill_order(
    order: Order,
    *,
    actor,
    method: FulfillmentMethod,
    request=None,
) -> Order:
    """Mark a pending order as sent, recording how and by whom.

    The fulfiller is always the acting account - never a name typed in - so no
    one can fulfil an order in someone else's name. Their name is stored as it
    is now, so later renames don't rewrite history. Nobody may fulfil an order
    they placed themselves.
    """
    method = FulfillmentMethod(method)
    actor = actor if getattr(actor, "pk", None) else None
    fulfiller_name = (
        (actor.display_name or actor.email or f"user {actor.pk}") if actor else "System"
    )[:150]
    with transaction.atomic():
        locked = _lock_order(order.pk)
        if locked is None:
            raise ShopError("not_found", "That order does not exist.", status=404)
        if actor is not None and locked.user_id == actor.pk:
            raise ShopError(
                "own_order", "You can't fulfil your own order; ask another admin.", status=403
            )
        if not _transition(locked, "fulfill"):
            raise ShopError("invalid_state", "Only a pending order can be fulfilled.")
        locked.fulfilled_at = timezone.now()
        locked.fulfillment_method = method
        locked.fulfilled_by = actor
        locked.fulfilled_by_name = fulfiller_name
        locked.save(
            update_fields=[
                "state",
                "fulfilled_at",
                "fulfillment_method",
                "fulfilled_by",
                "fulfilled_by_name",
                "updated_at",
            ]
        )
        record_audit(
            ORDER_FULFILLED,
            actor=actor,
            request=request,
            target=locked,
            metadata={"method": method.value, "fulfilled_by_name": fulfiller_name},
        )
    return locked


def _return_funds(order: Order, *, actor, request, action: str) -> Order:
    """Restock the item and put the currency back, exactly once."""
    item = ShopItem.objects.select_for_update().filter(pk=order.item_id).first()
    if item is not None:
        item.stock += order.quantity
        item.save(update_fields=["stock", "updated_at"])

    ledger.refund(
        user=order.user,
        amount=order.total_amount,
        reason=f"{action.title()} order #{order.pk}: {order.item.name}"[:200],
        idempotency_key=f"order:{order.pk}:refund",
    )
    order.refunded_amount = order.total_amount
    order.closed_at = timezone.now()
    if action == ORDER_CANCELLED:
        order.cancelled_at = order.closed_at
    order.save(
        update_fields=["state", "refunded_amount", "closed_at", "updated_at", "cancelled_at"]
    )
    record_audit(
        action,
        actor=actor,
        request=request,
        target=order,
        metadata={"amount": order.total_amount, "quantity": order.quantity},
    )
    return order


def _refuse_own_order(order: Order, actor, verb: str) -> None:
    """No admin moves money on their own order; another admin has to."""
    if actor is not None and getattr(actor, "pk", None) == order.user_id:
        raise ShopError(
            "own_order", f"You can't {verb} your own order; ask another admin.", status=403
        )


def cancel_order(order: Order, *, actor, request=None) -> Order:
    """An admin cancels an unfulfilled order; the buyer gets their currency back.

    Buyers can't cancel their own orders (the API allows admins only), and an
    admin can't cancel theirs either."""
    with transaction.atomic():
        locked = _lock_order(order.pk)
        if locked is None:
            raise ShopError("not_found", "That order does not exist.", status=404)
        _refuse_own_order(locked, actor, "cancel")
        if not _transition(locked, "cancel"):
            raise ShopError("invalid_state", "Only a pending order can be cancelled.")
        return _return_funds(locked, actor=actor, request=request, action=ORDER_CANCELLED)


def refund_order(order: Order, *, actor, request=None) -> Order:
    """An admin refunds a pending or fulfilled order (never their own)."""
    with transaction.atomic():
        locked = _lock_order(order.pk)
        if locked is None:
            raise ShopError("not_found", "That order does not exist.", status=404)
        _refuse_own_order(locked, actor, "refund")
        if not _transition(locked, "refund"):
            raise ShopError("invalid_state", "This order cannot be refunded.")
        return _return_funds(locked, actor=actor, request=request, action=ORDER_REFUNDED)
