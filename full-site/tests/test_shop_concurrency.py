"""Two orders racing for one balance: the buyer row lock must serialise them.

Real threads on a real PostgreSQL database, so the tests use ``transaction=True``
(each thread gets its own connection and the test data is committed) and skip on
SQLite, where ``select_for_update`` is a no-op.

The two threads buy *different* items on purpose: the item row lock already
serialises orders for the same item, so only distinct items leave the buyer's
balance as the thing that has to hold.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from waffle.models import Flag

from apps.ledger import services as ledger
from apps.ledger.models import LedgerEntry
from apps.shop.models import Order, OrderState, ShopItem
from apps.shop.services import ShopError, create_order

pytestmark = pytest.mark.django_db(transaction=True)

THREAD_TIMEOUT = 30
# Widens the gap between reading the balance and writing the charge so a missing
# buyer lock overdrafts on every run instead of only when the threads happen to
# interleave. With the lock the loser cannot reach the read until the winner has
# committed, so it costs one window, not two races.
BALANCE_WINDOW = 0.25


@pytest.fixture(autouse=True)
def _postgres_only():
    if connection.vendor != "postgresql":
        pytest.skip("row-level locks are only meaningful on PostgreSQL")


def _race_order(user_pk: int, item_pk: int, barrier: threading.Barrier, results: list[str]) -> None:
    """Place one order, released at the same moment as its competitor."""
    try:
        user = get_user_model().objects.get(pk=user_pk)
        barrier.wait(timeout=THREAD_TIMEOUT)
        create_order(user=user, item_id=item_pk, quantity=1)
        results.append("created")
    except ShopError as exc:
        results.append(exc.code)
    except Exception as exc:  # surfaced by the assertion on ``results``
        results.append(f"error: {exc!r}")
    finally:
        connection.close()


def test_two_orders_cannot_both_spend_the_same_balance(make_user, monkeypatch):
    original_balance = ledger.balance_for

    def slow_balance(user):
        value = original_balance(user)
        time.sleep(BALANCE_WINDOW)
        return value

    monkeypatch.setattr(ledger, "balance_for", slow_balance)

    Flag.objects.create(name="shop_open", everyone=True)
    user = make_user()
    stickers = ShopItem.objects.create(name="Sticker pack", price=30, stock=10)
    hoodie = ShopItem.objects.create(name="Hoodie", price=30, stock=10)
    # Exactly one order's worth: the second attempt must be refused, never overdrawn.
    LedgerEntry.objects.create(
        user=user,
        kind=LedgerEntry.Kind.SHIP,
        amount=30,
        seconds=30 * 720,
        reason="race grant",
        idempotency_key="race-grant:1",
    )

    barrier = threading.Barrier(2)
    results: list[str] = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(_race_order, user.pk, item.pk, barrier, results)
            for item in (stickers, hoodie)
        ]
        for future in futures:
            future.result(timeout=THREAD_TIMEOUT)

    assert sorted(results) == ["created", "insufficient_balance"], results
    orders = Order.objects.filter(user=user)
    assert orders.count() == 1
    assert orders.get().state == OrderState.PENDING.value
    assert LedgerEntry.objects.filter(kind=LedgerEntry.Kind.PURCHASE).count() == 1

    assert ledger.balance_for(user) == 0
    # Sum the append-only rows in order: the balance never dipped below zero.
    running = 0
    for amount in (
        LedgerEntry.objects.filter(user=user).order_by("id").values_list("amount", flat=True)
    ):
        running += amount
        assert running >= 0, f"balance went negative at ledger row total {running}"

    stickers.refresh_from_db()
    hoodie.refresh_from_db()
    assert stickers.stock + hoodie.stock == 19  # exactly one unit left the shop
