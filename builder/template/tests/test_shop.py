"""The shop: items, stock, orders, refunds and the shared ledger."""

from __future__ import annotations

import itertools

import pytest
from rest_framework.test import APIClient
from waffle.models import Flag

from apps.audit.models import AuditEvent
from apps.audit.services import ORDER_CANCELLED, ORDER_FULFILLED, ORDER_PLACED, ORDER_REFUNDED
from apps.ledger.models import LedgerEntry
from apps.shop.models import Order, OrderState, ShopItem

pytestmark = pytest.mark.django_db

ITEMS_URL = "/api/v1/shop/items/"
ORDERS_URL = "/api/v1/shop/orders/"
LEDGER_URL = "/api/v1/ledger/"
BALANCE_URL = "/api/v1/ledger/balance/"

_grants = itertools.count(1)


HCB = {"method": "hcb"}


@pytest.fixture
def open_shop(db):
    """The runtime switch is separate from ENABLE_SHOP and defaults to closed."""
    Flag.objects.create(name="shop_open", everyone=True)


def _api(user=None):
    client = APIClient()
    if user is not None:
        client.force_login(user)
    return client


def _item(**overrides):
    fields = {"name": "Sticker pack", "price": 30, "stock": 10}
    fields.update(overrides)
    return ShopItem.objects.create(**fields)


def _grant(user, amount):
    """Credit a balance the way an approved ship would."""
    return LedgerEntry.objects.create(
        user=user,
        kind=LedgerEntry.Kind.SHIP,
        amount=amount,
        seconds=amount * 720,
        reason="test grant",
        idempotency_key=f"test-grant:{next(_grants)}",
    )


def _order(user, item, *, quantity=1, idempotency_key=""):
    return Order.objects.create(
        user=user,
        item=item,
        quantity=quantity,
        unit_price=item.price,
        total_amount=item.price * quantity,
        idempotency_key=idempotency_key,
    )


def _buy(user, item, *, quantity=1, key=None):
    headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
    return _api(user).post(
        ORDERS_URL,
        {"item_id": item.pk, "quantity": quantity},
        format="json",
        **headers,
    )


# -- catalogue ---------------------------------------------------------------


def test_items_are_public_but_buying_needs_sign_in(open_shop):
    item = _item(name="Sticker pack", price=30)
    assert _api().get(ITEMS_URL).status_code == 200
    assert _api().post(ORDERS_URL, {"item_id": item.pk}, format="json").status_code == 403


def test_only_active_items_are_listed(open_shop, make_user):
    user = make_user()
    visible = _item(name="Sticker pack", price=30)
    _item(name="Retired hoodie", price=400, is_active=False)

    response = _api(user).get(ITEMS_URL)

    assert response.status_code == 200
    ids = [row["id"] for row in response.json()["results"]]
    assert ids == [visible.pk]


# -- placing an order --------------------------------------------------------


def test_order_charges_the_ledger_and_reserves_stock(open_shop, make_user):
    user = make_user()
    _grant(user, 100)
    item = _item(price=30, stock=5)

    response = _buy(user, item, quantity=2)

    assert response.status_code == 201, response.json()
    body = response.json()
    assert body["state"] == OrderState.PENDING.value
    assert body["total_amount"] == 60
    assert body["item"]["id"] == item.pk

    order = Order.objects.get(pk=body["id"])
    assert order.user == user
    assert order.quantity == 2

    item.refresh_from_db()
    assert item.stock == 3

    charge = LedgerEntry.objects.get(kind=LedgerEntry.Kind.PURCHASE)
    assert charge.amount == -60
    assert charge.idempotency_key == f"order:{order.pk}:charge"
    assert _api(user).get(BALANCE_URL).json()["balance"] == 40
    assert AuditEvent.objects.filter(action=ORDER_PLACED).exists()


def test_order_without_enough_balance_is_refused(open_shop, make_user):
    user = make_user()
    _grant(user, 20)
    item = _item(price=30, stock=5)

    response = _buy(user, item)

    assert response.status_code == 409
    assert response.json()["code"] == "insufficient_balance"
    assert not Order.objects.exists()
    assert not LedgerEntry.objects.filter(kind=LedgerEntry.Kind.PURCHASE).exists()
    item.refresh_from_db()
    assert item.stock == 5


def test_order_beyond_the_stock_is_refused(open_shop, make_user):
    user = make_user()
    _grant(user, 1000)
    item = _item(price=30, stock=1)

    response = _buy(user, item, quantity=2)

    assert response.status_code == 409
    assert response.json()["code"] == "out_of_stock"
    assert not Order.objects.exists()
    item.refresh_from_db()
    assert item.stock == 1


def test_quantity_must_be_within_bounds(open_shop, make_user):
    user = make_user()
    _grant(user, 1000)
    item = _item()

    assert _buy(user, item, quantity=0).status_code == 400
    assert _buy(user, item, quantity=11).status_code == 400
    assert not Order.objects.exists()


def test_an_inactive_item_cannot_be_ordered(open_shop, make_user):
    user = make_user()
    _grant(user, 1000)
    item = _item(is_active=False)

    response = _buy(user, item)

    assert response.status_code == 409
    assert response.json()["code"] == "item_unavailable"
    assert not Order.objects.exists()


def test_unknown_item_is_not_found(open_shop, make_user):
    user = make_user()
    _grant(user, 100)

    response = _api(user).post(ORDERS_URL, {"item_id": 999999, "quantity": 1}, format="json")

    assert response.status_code == 404


def test_a_replayed_order_returns_the_first_order(open_shop, make_user):
    user = make_user()
    _grant(user, 100)
    item = _item(price=30, stock=5)

    first = _buy(user, item, key="buy-1")
    replay = _buy(user, item, key="buy-1")

    assert first.status_code == 201
    assert replay.status_code == 200
    assert replay.json()["id"] == first.json()["id"]
    assert Order.objects.count() == 1
    assert LedgerEntry.objects.filter(kind=LedgerEntry.Kind.PURCHASE).count() == 1
    item.refresh_from_db()
    assert item.stock == 4
    assert _api(user).get(BALANCE_URL).json()["balance"] == 70


def test_closed_shop_refuses_orders(make_user):
    user = make_user()
    _grant(user, 100)
    item = _item()

    response = _buy(user, item)

    assert response.status_code == 403
    assert response.json()["code"] == "shop_closed"
    assert not Order.objects.exists()


# -- cancel ------------------------------------------------------------------


def test_an_admin_cancels_and_the_buyer_gets_everything_back(open_shop, make_user):
    user = make_user()
    admin = make_user(role="admin")
    _grant(user, 100)
    item = _item(price=30, stock=5)
    order_id = _buy(user, item, quantity=2).json()["id"]

    response = _api(admin).post(f"{ORDERS_URL}{order_id}/cancel/")

    assert response.status_code == 200, response.json()
    order = Order.objects.get(pk=order_id)
    assert order.state == OrderState.CANCELLED.value
    assert order.refunded_amount == 60
    assert order.closed_at is not None
    item.refresh_from_db()
    assert item.stock == 5
    assert _api(user).get(BALANCE_URL).json()["balance"] == 100
    assert LedgerEntry.objects.filter(kind=LedgerEntry.Kind.REFUND, amount=60).exists()
    assert AuditEvent.objects.filter(action=ORDER_CANCELLED).exists()


def test_a_cancelled_order_cannot_be_cancelled_again(open_shop, make_user):
    user = make_user()
    admin = make_user(role="admin")
    _grant(user, 100)
    item = _item()
    order_id = _buy(user, item).json()["id"]

    assert _api(admin).post(f"{ORDERS_URL}{order_id}/cancel/").status_code == 200
    second = _api(admin).post(f"{ORDERS_URL}{order_id}/cancel/")

    assert second.status_code == 409
    assert second.json()["code"] == "invalid_state"
    assert LedgerEntry.objects.filter(kind=LedgerEntry.Kind.REFUND).count() == 1
    assert _api(user).get(BALANCE_URL).json()["balance"] == 100


def test_only_admins_can_cancel(open_shop, make_user):
    buyer = make_user()
    other = make_user()
    reviewer = make_user(is_reviewer=True)
    admin = make_user(role="admin")
    _grant(buyer, 100)
    item = _item()
    order_id = _buy(buyer, item).json()["id"]

    # Not even the buyer can cancel their own order.
    for who in (buyer, other, reviewer):
        assert _api(who).post(f"{ORDERS_URL}{order_id}/cancel/").status_code == 403
    assert _api(admin).post(f"{ORDERS_URL}999999/cancel/").status_code == 404
    assert Order.objects.get(pk=order_id).state == OrderState.PENDING.value
    assert _api(buyer).get(BALANCE_URL).json()["balance"] == 100 - item.price


# -- fulfilment and refunds ---------------------------------------------------


def test_a_buyer_cannot_fulfil_their_own_order(open_shop, make_user):
    user = make_user()
    _grant(user, 100)
    item = _item()
    order_id = _buy(user, item).json()["id"]

    response = _api(user).post(f"{ORDERS_URL}{order_id}/fulfill/")

    assert response.status_code == 403
    assert Order.objects.get(pk=order_id).state == OrderState.PENDING.value


def test_an_admin_fulfils_an_order(open_shop, make_user):
    buyer = make_user()
    admin = make_user(role="admin")
    _grant(buyer, 100)
    item = _item()
    order_id = _buy(buyer, item).json()["id"]

    response = _api(admin).post(f"{ORDERS_URL}{order_id}/fulfill/", HCB, format="json")

    assert response.status_code == 200, response.json()
    assert response.json()["state"] == OrderState.FULFILLED.value
    assert response.json()["fulfillment_method"] == "hcb"
    order = Order.objects.get(pk=order_id)
    assert order.fulfilled_at is not None
    assert order.fulfilled_by == admin and order.fulfilled_by_name == admin.display_name
    event = AuditEvent.objects.get(action=ORDER_FULFILLED)
    assert event.metadata == {"method": "hcb", "fulfilled_by_name": admin.display_name}
    # A fulfilled order can't be cancelled any more (refund it instead).
    assert _api(admin).post(f"{ORDERS_URL}{order_id}/cancel/").status_code == 409


def test_an_admin_refunds_a_fulfilled_order(open_shop, make_user):
    buyer = make_user()
    admin = make_user(role="admin")
    _grant(buyer, 100)
    item = _item(price=40, stock=3)
    order_id = _buy(buyer, item, quantity=2).json()["id"]
    assert (
        _api(admin).post(f"{ORDERS_URL}{order_id}/fulfill/", HCB, format="json").status_code == 200
    )

    response = _api(admin).post(f"{ORDERS_URL}{order_id}/refund/")

    assert response.status_code == 200, response.json()
    order = Order.objects.get(pk=order_id)
    assert order.state == OrderState.REFUNDED.value
    assert order.refunded_amount == 80
    item.refresh_from_db()
    assert item.stock == 3
    assert _api(buyer).get(BALANCE_URL).json()["balance"] == 100
    assert AuditEvent.objects.filter(action=ORDER_REFUNDED).exists()

    again = _api(admin).post(f"{ORDERS_URL}{order_id}/refund/")
    assert again.status_code == 409
    assert LedgerEntry.objects.filter(kind=LedgerEntry.Kind.REFUND).count() == 1


def test_a_buyer_cannot_refund_their_own_order(open_shop, make_user):
    user = make_user()
    _grant(user, 100)
    item = _item()
    order_id = _buy(user, item).json()["id"]

    assert _api(user).post(f"{ORDERS_URL}{order_id}/refund/").status_code == 403
    assert Order.objects.get(pk=order_id).state == OrderState.PENDING.value


def test_orders_are_listed_for_the_buyer_only(open_shop, make_user):
    buyer = make_user()
    other = make_user()
    _grant(buyer, 100)
    item = _item()
    order_id = _buy(buyer, item).json()["id"]

    mine = _api(buyer).get(ORDERS_URL)
    theirs = _api(other).get(ORDERS_URL)

    assert [row["id"] for row in mine.json()["results"]] == [order_id]
    assert theirs.json()["results"] == []
    assert _api(other).get(f"{ORDERS_URL}{order_id}/").status_code == 404


# -- ledger view --------------------------------------------------------------


def test_ledger_shows_signed_rows(open_shop, make_user):
    user = make_user()
    other = make_user()
    _grant(user, 100)
    _grant(other, 500)
    _buy(user, _item(price=30))

    response = _api(user).get(LEDGER_URL)

    assert response.status_code == 200
    rows = response.json()["results"]
    assert [row["kind"] for row in rows] == ["purchase", "ship"]
    assert [row["amount"] for row in rows] == [-30, 100]
    assert _api(user).get(BALANCE_URL).json()["balance"] == 70


def test_an_empty_balance_is_zero(open_shop, make_user):
    user = make_user()

    assert _api(user).get(BALANCE_URL).json()["balance"] == 0


@pytest.mark.parametrize(
    ("body", "method"),
    [
        ({"method": "hcb"}, "hcb"),
        ({"method": "physical", "physical_from": "hq"}, "physical_hq"),
        ({"method": "physical", "physical_from": "local"}, "physical_local"),
    ],
)
def test_fulfilment_records_how_and_by_whom(open_shop, make_user, body, method):
    buyer, admin = make_user(), make_user(role="admin", display_name="Grace Admin")
    _grant(buyer, 100)
    order_id = _buy(buyer, _item()).json()["id"]

    # A name sent by the client is ignored: the fulfiller is whoever is signed in.
    response = _api(admin).post(
        f"{ORDERS_URL}{order_id}/fulfill/",
        {**body, "fulfilled_by_name": "Someone Else"},
        format="json",
    )

    assert response.status_code == 200, response.json()
    order = Order.objects.get(pk=order_id)
    assert order.fulfillment_method == method
    assert order.fulfilled_by == admin
    assert order.fulfilled_by_name == "Grace Admin"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"method": "post"},
        {"method": "physical"},
        {"method": "physical", "physical_from": "mars"},
    ],
)
def test_fulfilment_needs_a_valid_method(open_shop, make_user, body):
    buyer, admin = make_user(), make_user(role="admin")
    _grant(buyer, 100)
    order_id = _buy(buyer, _item()).json()["id"]

    response = _api(admin).post(f"{ORDERS_URL}{order_id}/fulfill/", body, format="json")

    assert response.status_code == 400
    order = Order.objects.get(pk=order_id)
    assert order.state == OrderState.PENDING.value and order.fulfillment_method == ""


def test_an_admin_cannot_fulfil_their_own_order(open_shop, make_user):
    admin = make_user(role="admin")
    _grant(admin, 100)
    order_id = _buy(admin, _item()).json()["id"]

    response = _api(admin).post(f"{ORDERS_URL}{order_id}/fulfill/", HCB, format="json")

    assert response.status_code == 403
    assert response.json()["code"] == "own_order"
    order = Order.objects.get(pk=order_id)
    assert order.state == OrderState.PENDING.value and order.fulfilled_by is None

    # Another admin can.
    other = make_user(role="admin")
    assert (
        _api(other).post(f"{ORDERS_URL}{order_id}/fulfill/", HCB, format="json").status_code == 200
    )
