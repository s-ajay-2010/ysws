"""The admin panel: who can open it, and that its actions use the real services."""

from __future__ import annotations

import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.audit.models import AuditEvent
from apps.audit.services import SHOP_ITEM_DELETED, SHOP_ITEM_SAVED
from apps.shop.models import Order, ShopItem

pytestmark = pytest.mark.django_db

PAGES = ["/admin", "/admin/orders/", "/admin/shop/", "/admin/users/"]


@pytest.fixture
def admin_client(client, make_user):
    admin = make_user(role="admin", display_name="Ada Admin")
    client.force_login(admin)
    return client


def test_panel_needs_sign_in(client):
    for url in PAGES:
        response = client.get(url)
        assert response.status_code == 302
        assert response["Location"].startswith("/api/v1/auth/login")


@pytest.mark.parametrize("is_reviewer", [False, True])
def test_panel_is_closed_to_non_admins(client, make_user, is_reviewer):
    client.force_login(make_user(is_reviewer=is_reviewer))
    for url in PAGES:
        assert client.get(url).status_code == 403


def test_every_panel_page_renders_for_an_admin(admin_client):
    for url in PAGES:
        response = admin_client.get(url)
        assert response.status_code == 200
        assert b"YSWS panel" in response.content


def test_orders_page_lists_and_filters(admin_client, make_user):
    buyer = make_user(display_name="Grace Buyer")
    item = ShopItem.objects.create(name="Smolhaj", price=40, hours_equivalent=8, stock=3)
    Order.objects.create(user=buyer, item=item, quantity=1, unit_price=40, total_amount=40)

    page = admin_client.get("/admin/orders/")
    assert b"Grace Buyer" in page.content
    assert b"/api/v1/shop/orders/" in page.content

    assert b"Grace Buyer" not in admin_client.get("/admin/orders/?state=fulfilled").content
    assert b"Grace Buyer" in admin_client.get("/admin/orders/?q=smol").content


def test_admin_adds_an_item_and_it_is_audited(admin_client):
    response = admin_client.post(
        "/admin/shop/",
        {
            "name": "Sticker pack",
            "description": "Shiny",
            "price": "25",
            "stock": "10",
            "is_active": "on",
        },
    )
    assert response.status_code == 302
    item = ShopItem.objects.get(name="Sticker pack")
    assert item.price == 25
    assert str(item.hours_equivalent) == "5.00"  # 25 TK at 5 TK/hour
    event = AuditEvent.objects.get(action=SHOP_ITEM_SAVED)
    assert event.target_id == str(item.pk)
    assert event.metadata["created"] is True


def test_admin_edits_an_item_and_can_hide_it(admin_client):
    item = ShopItem.objects.create(name="Mug", price=50, hours_equivalent=10, stock=2)
    admin_client.post(
        "/admin/shop/",
        {"item_id": str(item.pk), "name": "Mug", "description": "", "price": "60", "stock": "4"},
    )
    item.refresh_from_db()
    assert (item.price, item.stock, item.is_active) == (60, 4, False)
    assert str(item.hours_equivalent) == "12.00"
    assert AuditEvent.objects.get(action=SHOP_ITEM_SAVED).metadata["created"] is False


def test_invalid_item_changes_nothing(admin_client):
    admin_client.post("/admin/shop/", {"name": "", "price": "-1", "stock": "1"})
    assert ShopItem.objects.count() == 0
    assert AuditEvent.objects.filter(action=SHOP_ITEM_SAVED).count() == 0


def test_item_writes_are_admin_only(client, make_user):
    client.force_login(make_user(role="user"))
    response = client.post("/admin/shop/", {"name": "Hack", "price": "1", "stock": "1"})
    assert response.status_code == 403
    assert ShopItem.objects.count() == 0


def test_users_page_searches(admin_client, make_user):
    make_user(display_name="Linus Torvalds")
    assert b"Linus Torvalds" in admin_client.get("/admin/users/?q=linus").content
    assert b"Linus Torvalds" not in admin_client.get("/admin/users/?q=nobody").content


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _item_post(**extra):
    data = {"name": "Poster", "description": "", "price": "10", "stock": "1", "is_active": "on"}
    data.update(extra)
    return data


def test_admin_adds_an_item_with_a_picture(admin_client, django_capture_on_commit_callbacks):
    upload = SimpleUploadedFile("evil.svg", PNG, content_type="image/svg+xml")
    with django_capture_on_commit_callbacks(execute=True):
        admin_client.post("/admin/shop/", _item_post(image=upload))
    item = ShopItem.objects.get(name="Poster")
    # Stored under the extension its content proves, not the one it was sent with.
    assert item.image.name.startswith("shop/items/item") and item.image.name.endswith(".png")
    assert default_storage.exists(item.image.name)
    assert item.image.url.encode() in admin_client.get("/admin/shop/").content


def test_a_non_image_upload_is_refused(admin_client):
    upload = SimpleUploadedFile("pic.png", b"<svg onload=alert(1)>", content_type="image/png")
    admin_client.post("/admin/shop/", _item_post(image=upload))
    assert ShopItem.objects.count() == 0


def test_replacing_and_removing_a_picture_deletes_the_old_file(
    admin_client, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        admin_client.post("/admin/shop/", _item_post(image=SimpleUploadedFile("a.png", PNG)))
    item = ShopItem.objects.get()
    first = item.image.name

    with django_capture_on_commit_callbacks(execute=True):
        admin_client.post(
            "/admin/shop/",
            _item_post(item_id=str(item.pk), image=SimpleUploadedFile("b.png", PNG)),
        )
    item.refresh_from_db()
    second = item.image.name
    assert second != first
    assert not default_storage.exists(first)

    with django_capture_on_commit_callbacks(execute=True):
        admin_client.post("/admin/shop/", _item_post(item_id=str(item.pk), **{"image-clear": "on"}))
    item.refresh_from_db()
    assert not item.image
    assert not default_storage.exists(second)


def test_admin_deletes_an_item_and_it_is_audited(admin_client, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        admin_client.post("/admin/shop/", _item_post(image=SimpleUploadedFile("a.png", PNG)))
    item = ShopItem.objects.get()
    picture = item.image.name

    with django_capture_on_commit_callbacks(execute=True):
        response = admin_client.post("/admin/shop/", {"action": "delete", "item_id": str(item.pk)})
    assert response.status_code == 302
    assert ShopItem.objects.count() == 0
    assert not default_storage.exists(picture)
    event = AuditEvent.objects.get(action=SHOP_ITEM_DELETED)
    assert event.target_id == str(item.pk)
    assert event.metadata["name"] == "Poster"


def test_an_item_with_orders_cannot_be_deleted(admin_client, make_user):
    item = ShopItem.objects.create(name="Smolhaj", price=40, hours_equivalent=8, stock=3)
    Order.objects.create(user=make_user(), item=item, quantity=1, unit_price=40, total_amount=40)
    admin_client.post("/admin/shop/", {"action": "delete", "item_id": str(item.pk)})
    assert ShopItem.objects.filter(pk=item.pk).exists()
    assert not AuditEvent.objects.filter(action=SHOP_ITEM_DELETED).exists()


def test_deleting_is_admin_only(client, make_user):
    item = ShopItem.objects.create(name="Mug", price=50, hours_equivalent=10, stock=2)
    client.force_login(make_user(role="user"))
    response = client.post("/admin/shop/", {"action": "delete", "item_id": str(item.pk)})
    assert response.status_code == 403
    assert ShopItem.objects.filter(pk=item.pk).exists()


# -- users -------------------------------------------------------------------


def _user_post(user, **extra):
    from apps.ledger.services import balance_for

    balance = balance_for(user)
    data = {
        "user_id": str(user.pk),
        "display_name": user.display_name,
        "email": user.email or "",
        "slack_id": user.slack_id or "",
        "role": user.role,
        "is_reviewer": "on" if user.is_reviewer else None,
        "is_active": "on" if user.is_active else "",
        "banned_reason": user.banned_reason,
        "balance": str(balance),
        "balance_was": str(balance),
        "balance_reason": "",
        "verification_status": user.verification_status,
        "address_street": user.address_street,
        "address_city": user.address_city,
        "address_region": user.address_region,
        "address_postal_code": user.address_postal_code,
        "address_country": user.address_country,
    }
    if user.is_staff:
        data["is_staff"] = "on"
    if user.is_superuser:
        data["is_superuser"] = "on"
    if user.is_eligible:
        data["is_eligible"] = "on"
    if user.is_banned:
        data["is_banned"] = "on"
    data.update(extra)
    return {k: v for k, v in data.items() if v is not None}


def test_users_page_shows_balances(admin_client, make_user):
    from apps.ledger.services import adjust

    person = make_user(display_name="Rich Person")
    adjust(user=person, amount=42, reason="seed", idempotency_key="t1")
    page = admin_client.get("/admin/users/")
    assert b"42 TK" in page.content
    assert b'data-balance="42"' in page.content


def test_admin_edits_profile_role_and_ban_from_the_panel(admin_client, make_user):
    from apps.audit.services import ACCOUNT_BANNED, ACCOUNT_REVIEWER_CHANGED, ACCOUNT_UPDATED

    person = make_user(display_name="Old Name")
    response = admin_client.post(
        "/admin/users/",
        _user_post(
            person,
            display_name="New Name",
            is_reviewer="on",
            is_banned="on",
            banned_reason="spam",
            back_q="New",
        ),
    )
    assert response.status_code == 302
    assert response["Location"] == "/admin/users/?q=New"
    person.refresh_from_db()
    assert person.display_name == "New Name"
    assert person.role == "user" and person.is_reviewer
    assert person.is_banned and person.banned_reason == "spam"
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {ACCOUNT_UPDATED, ACCOUNT_REVIEWER_CHANGED, ACCOUNT_BANNED} <= actions


def test_ban_needs_a_reason(admin_client, make_user):
    person = make_user()
    admin_client.post("/admin/users/", _user_post(person, is_banned="on", banned_reason=""))
    person.refresh_from_db()
    assert not person.is_banned


def test_admin_sets_a_balance_through_the_ledger(admin_client, make_user):
    from apps.audit.services import LEDGER_ADJUSTED
    from apps.ledger.models import LedgerEntry
    from apps.ledger.services import adjust, balance_for

    person = make_user()
    adjust(user=person, amount=10, reason="seed", idempotency_key="t2")
    admin_client.post(
        "/admin/users/", _user_post(person, balance="35", balance_reason="workshop prize")
    )
    assert balance_for(person) == 35
    entry = LedgerEntry.objects.filter(user=person).first()
    assert entry.kind == LedgerEntry.Kind.ADJUSTMENT and entry.amount == 25
    event = AuditEvent.objects.get(action=LEDGER_ADJUSTED)
    assert event.metadata["from"] == 10 and event.metadata["to"] == 35

    # A balance change needs a reason, and a stale form is refused.
    admin_client.post("/admin/users/", _user_post(person, balance="50", balance_reason=""))
    assert balance_for(person) == 35
    admin_client.post(
        "/admin/users/",
        _user_post(person, balance="50", balance_was="10", balance_reason="again"),
    )
    assert balance_for(person) == 35


def test_admin_cannot_lock_themselves_out(client, make_user):
    admin = make_user(role="admin")
    client.force_login(admin)
    client.post("/admin/users/", _user_post(admin, role="user"))
    client.post("/admin/users/", _user_post(admin, is_active=""))
    client.post("/admin/users/", _user_post(admin, is_banned="on", banned_reason="x"))
    admin.refresh_from_db()
    assert admin.role == "admin" and admin.is_active and not admin.is_banned


def test_blank_slack_ids_do_not_collide(admin_client, make_user):
    a, b = make_user(slack_id="U1"), make_user(slack_id="U2")
    admin_client.post("/admin/users/", _user_post(a, slack_id=""))
    admin_client.post("/admin/users/", _user_post(b, slack_id=""))
    a.refresh_from_db()
    b.refresh_from_db()
    assert a.slack_id is None and b.slack_id is None


def test_user_edits_are_admin_only(client, make_user):
    reviewer = make_user(is_reviewer=True)
    person = make_user(display_name="Keep Me")
    client.force_login(reviewer)
    assert client.post("/admin/users/", _user_post(person, display_name="X")).status_code == 403
    person.refresh_from_db()
    assert person.display_name == "Keep Me"


def test_admin_edits_address_and_verification(admin_client, make_user):
    person = make_user()
    admin_client.post(
        "/admin/users/",
        _user_post(
            person,
            verification_status="verified",
            address_street="1 Bean St",
            address_city="Java",
            address_country="ID",
        ),
    )
    person.refresh_from_db()
    assert person.verification_status == "verified"
    assert person.address == "1 Bean St, Java, ID"


def test_only_a_superuser_changes_django_admin_access(client, make_user):
    admin = make_user(role="admin")
    person = make_user()
    client.force_login(admin)
    client.post("/admin/users/", _user_post(person, is_staff="on", is_superuser="on"))
    person.refresh_from_db()
    assert not person.is_staff and not person.is_superuser

    boss = make_user(role="admin", is_superuser=True, is_staff=True)
    client.force_login(boss)
    client.post("/admin/users/", _user_post(person, is_staff="on"))
    person.refresh_from_db()
    assert person.is_staff and not person.is_superuser

    # Their own access is locked, even for a superuser.
    client.post("/admin/users/", _user_post(boss, is_superuser=None))
    boss.refresh_from_db()
    assert boss.is_superuser


def test_role_change_is_not_undone_by_an_untouched_staff_box(client, make_user):
    boss = make_user(role="admin", is_superuser=True, is_staff=True)
    person = make_user()
    client.force_login(boss)
    # Promoting to admin grants staff; the unticked (unchanged) box must not revoke it.
    client.post("/admin/users/", _user_post(person, role="admin"))
    person.refresh_from_db()
    assert person.role == "admin" and person.is_staff


def test_reviewer_flag_is_separate_from_role(admin_client, make_user):
    person = make_user()
    admin_client.post("/admin/users/", _user_post(person, is_reviewer="on"))
    person.refresh_from_db()
    assert person.is_reviewer and person.role == "user" and person.can_review
    assert not person.is_admin_role and not person.is_staff

    # Promoting to admin keeps the flag; dropping the flag doesn't touch the role.
    admin_client.post("/admin/users/", _user_post(person, role="admin", is_reviewer=None))
    person.refresh_from_db()
    assert person.role == "admin" and not person.is_reviewer and person.can_review
    assert b"Reviewer</th>" in admin_client.get("/admin/users/").content


def test_shop_page_uses_the_big_new_card_only_when_empty(admin_client):
    empty = admin_client.get("/admin/shop/").content
    assert b'class="pj new" id="newi"' in empty
    assert b'class="sm" id="newi"' not in empty

    ShopItem.objects.create(name="Mug", price=50, hours_equivalent=10, stock=2)
    listed = admin_client.get("/admin/shop/").content
    assert b'class="sm" id="newi"' in listed
    assert b'class="pj new"' not in listed
    assert b'data-act="edit"' in listed


def test_saved_banner_has_a_close_button(admin_client, make_user):
    person = make_user()
    response = admin_client.post("/admin/users/", _user_post(person), follow=True)
    assert b'class="msg success"' in response.content
    assert b'class="msg-x"' in response.content
    assert b"web/messages.js" in response.content


def test_admin_and_admin_slash_both_reach_the_panel(admin_client):
    assert admin_client.get("/admin").status_code == 200
    slash = admin_client.get("/admin/")
    assert slash.status_code == 302 and slash["Location"] == "/admin"
    assert admin_client.get("/admin/", follow=True).status_code == 200


def test_old_panel_links_redirect(admin_client):
    assert admin_client.get("/panel/")["Location"] == "/admin"
    moved = admin_client.get("/panel/users/?q=ada")
    assert moved.status_code == 302 and moved["Location"] == "/admin/users/?q=ada"


def test_django_admin_lives_at_django_admin(admin_client):
    page = admin_client.get("/admin")
    assert b'href="/django-admin/"' in page.content
    assert admin_client.get("/django-admin/").status_code == 200


def test_orders_page_has_the_fulfil_pop_up_and_shows_how(admin_client, make_user):
    from apps.shop.models import FulfillmentMethod
    from apps.shop.services import fulfill_order

    buyer = make_user(display_name="Grace Buyer")
    item = ShopItem.objects.create(name="Smolhaj", price=40, hours_equivalent=8, stock=3)
    pending = Order.objects.create(
        user=buyer, item=item, quantity=1, unit_price=40, total_amount=40
    )
    done = Order.objects.create(user=buyer, item=item, quantity=1, unit_price=40, total_amount=40)
    fulfill_order(
        done, actor=make_user(display_name="Linus"), method=FulfillmentMethod.PHYSICAL_LOCAL
    )

    page = admin_client.get("/admin/orders/").content.decode()
    assert 'name="method" value="hcb"' in page and 'name="physical_from" value="local"' in page
    # The fulfiller is shown (the signed-in admin), with no field to change it.
    assert '<p class="ff-who">Ada Admin' in page
    assert 'name="fulfilled_by_name"' not in page
    assert f'data-url="/api/v1/shop/orders/{pending.pk}/fulfill/"' in page
    assert "Physical (local) &middot; by Linus" in page


def test_an_admins_own_order_has_no_usable_fulfil_button(client, make_user):
    admin = make_user(role="admin")
    item = ShopItem.objects.create(name="Smolhaj", price=40, hours_equivalent=8, stock=3)
    own = Order.objects.create(user=admin, item=item, quantity=1, unit_price=40, total_amount=40)
    client.force_login(admin)

    page = client.get("/admin/orders/").content.decode()
    assert f"/api/v1/shop/orders/{own.pk}/fulfill/" not in page
    assert "fulfil your own order" in page


def test_admins_can_cancel_pending_orders_from_the_panel(admin_client, make_user):
    buyer = make_user()
    item = ShopItem.objects.create(name="Smolhaj", price=40, hours_equivalent=8, stock=3)
    order = Order.objects.create(user=buyer, item=item, quantity=1, unit_price=40, total_amount=40)
    page = admin_client.get("/admin/orders/").content.decode()
    assert f'data-act="cancel" data-url="/api/v1/shop/orders/{order.pk}/cancel/"' in page


def test_orders_filter_by_number_fulfiller_and_state(admin_client, make_user):
    from apps.shop.models import FulfillmentMethod
    from apps.shop.services import fulfill_order

    buyer = make_user(display_name="Grace Buyer")
    item = ShopItem.objects.create(name="Smolhaj", price=40, hours_equivalent=8, stock=3)
    first = Order.objects.create(user=buyer, item=item, quantity=1, unit_price=40, total_amount=40)
    second = Order.objects.create(user=buyer, item=item, quantity=1, unit_price=40, total_amount=40)
    fulfill_order(second, actor=make_user(display_name="Linus Ships"), method=FulfillmentMethod.HCB)

    def numbers(qs):
        page = admin_client.get(f"/admin/orders/{qs}").content.decode()
        return {o.pk for o in (first, second) if f"<td>{o.pk}</td>" in page}, page

    assert numbers(f"?q={first.pk}")[0] == {first.pk}
    assert numbers(f"?q=%23{second.pk}")[0] == {second.pk}
    assert numbers("?q=linus")[0] == {second.pk}
    assert numbers("?state=pending")[0] == {first.pk}
    assert numbers("?state=fulfilled&q=grace")[0] == {second.pk}

    _, page = numbers("?state=pending")
    assert "1 order matches" in page and ">Clear</a>" in page
    assert "2 orders" in numbers("")[1] and ">Clear</a>" not in numbers("")[1]
