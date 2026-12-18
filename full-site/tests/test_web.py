from __future__ import annotations

import pytest

from apps.projects.checks import CheckResult, CheckStatus
from apps.projects.models import Project
from apps.projects.services import CheckOutcome, CheckSource

pytestmark = pytest.mark.django_db

PASSED_CHECK = CheckOutcome(
    result=CheckResult(CheckStatus.PASSED, [], {}),
    source=CheckSource.GITHUB,
)


def test_home_page_is_public(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"Sign in with Hack Club" in response.content


def test_orders_require_sign_in(client):
    response = client.get("/orders/")
    assert response.status_code == 302
    assert response["Location"].startswith("/api/v1/auth/login")


def test_home_shows_the_signed_in_users_projects(client, make_user):
    user = make_user(display_name="Ada Lovelace")
    Project.objects.create(user=user, name="Analytical engine", description="A mechanical computer")
    client.force_login(user)

    response = client.get("/home")

    assert response.status_code == 200
    assert b"A mechanical computer" in response.content
    assert b"Orders" in response.content


def test_shop_and_rsvp_are_public(client):
    assert client.get("/shop/").status_code == 200
    page = client.get("/rsvp")
    assert page.status_code == 200
    assert b"RSVP" in page.content


def _ship_project(user, **fields):
    values = {
        "repo_url": "https://github.com/example/engine",
        "demo_url": "https://engine.example",
        "total_seconds": 3600,
    }
    values.update(fields)
    return Project.objects.create(user=user, name="Analytical engine", **values)


def test_ship_page_requires_sign_in(client):
    response = client.get("/projects/1/ship/")
    assert response.status_code == 302
    assert response["Location"].startswith("/api/v1/auth/login")


def test_ship_page_hides_another_users_project(client, make_user):
    owner = make_user()
    project = _ship_project(owner)
    client.force_login(make_user())

    assert client.get(f"/projects/{project.pk}/ship/").status_code == 404


def test_logout_clears_the_session_and_redirects_home(client, make_user):
    client.force_login(make_user())

    response = client.post("/logout/")

    assert response.status_code == 302
    assert response["Location"] == "/"
    assert client.get("/orders/").status_code == 302


def test_shop_lists_items_and_orders_page_lists_orders(client, make_user):
    from apps.shop.models import Order, ShopItem

    user = make_user()
    item = ShopItem.objects.create(name="Smolhaj", price=40, hours_equivalent=4, stock=3)
    Order.objects.create(user=user, item=item, quantity=1, unit_price=40, total_amount=40)
    client.force_login(user)

    shop = client.get("/shop/")
    assert b"Smolhaj" in shop.content and b"40 TK (4h)" in shop.content

    orders = client.get("/orders/")
    assert orders.status_code == 200
    assert b"Waiting for fulfillment" in orders.content
    assert b"/api/v1/shop/orders/" not in orders.content  # buyers cannot cancel


def test_new_project_is_a_big_card_only_with_no_projects(client, make_user):
    user = make_user()
    client.force_login(user)
    assert b'class="pj new" id="newp"' in client.get("/home").content

    Project.objects.create(user=user, name="Engine")
    page = client.get("/home").content
    assert b'class="sm" id="newp"' in page
    assert b'class="pj new"' not in page
    assert b'class="sm ed" data-act="edit"' in page


def test_buyers_orders_page_has_no_cancel_button(client, make_user):
    from apps.shop.models import Order, ShopItem

    user = make_user()
    item = ShopItem.objects.create(name="Smolhaj", price=40, hours_equivalent=4, stock=3)
    order = Order.objects.create(user=user, item=item, quantity=1, unit_price=40, total_amount=40)
    client.force_login(user)

    page = client.get("/orders/").content.decode()
    assert "Waiting for fulfillment" in page
    assert f"/api/v1/shop/orders/{order.pk}/cancel/" not in page


def test_docs_page_is_a_public_work_in_progress(client):
    page = client.get("/docs")
    assert page.status_code == 200
    assert b"This is a WIP" in page.content
    assert b"/api/v1/docs" not in page.content  # no API reference mention
    assert b"API reference" not in page.content
    slash = client.get("/docs/")
    assert slash.status_code == 302 and slash["Location"] == "/docs"


def test_nav_docs_link_points_at_docs(client, make_user):
    assert b'href="/docs">Docs</a>' in client.get("/shop/").content
    client.force_login(make_user(role="admin"))
    for url in ("/", "/orders/", "/settings/", "/admin"):
        assert b'href="/docs">Docs</a>' in client.get(url).content, url


def test_api_reference_still_lives_under_the_api(client, make_user):
    # Signed-in users only: the schema maps every endpoint.
    assert client.get("/api/v1/docs").status_code in (401, 403)
    assert client.get("/api/v1/schema").status_code in (401, 403)
    client.force_login(make_user())
    assert client.get("/api/v1/docs").status_code == 200


def test_buyers_can_filter_their_orders_by_state(client, make_user):
    from apps.shop.models import FulfillmentMethod, Order, ShopItem
    from apps.shop.services import fulfill_order

    user, other = make_user(), make_user()
    mug = ShopItem.objects.create(name="Java Mug", price=60, hours_equivalent=12, stock=9)
    plush = ShopItem.objects.create(name="Duke Plushie", price=90, hours_equivalent=18, stock=9)

    def order(owner, item):
        return Order.objects.create(
            user=owner, item=item, quantity=1, unit_price=item.price, total_amount=item.price
        )

    order(user, mug)
    shipped = order(user, plush)
    order(other, plush)  # someone else's order never shows up
    fulfill_order(shipped, actor=make_user(role="admin"), method=FulfillmentMethod.HCB)
    client.force_login(user)

    def shown(qs):
        page = client.get(f"/orders/{qs}").content.decode()
        return {name for name in ("Java Mug", "Duke Plushie") if f"{name} \u00d7" in page}, page

    assert shown("")[0] == {"Java Mug", "Duke Plushie"}
    assert shown("?state=pending")[0] == {"Java Mug"}
    assert shown("?state=fulfilled")[0] == {"Duke Plushie"}
    assert shown("?state=bogus")[0] == {"Java Mug", "Duke Plushie"}  # unknown = all

    found, page = shown("?state=cancelled")
    assert found == set() and "No orders in this state." in page
    assert "0 orders match" in page

    page = shown("")[1]
    assert 'name="state"' in page and "Waiting for fulfillment</option>" in page
    assert "2 orders" in page
    # The dropdown is the whole filter: no search box, and it applies on change.
    assert 'name="q"' not in page and 'type="search"' not in page
    assert "web/orders_filter.js" in page


def test_the_filter_is_hidden_until_you_have_orders(client, make_user):
    client.force_login(make_user())
    page = client.get("/orders/").content.decode()
    assert "No orders yet." in page
    assert 'id="order-filters"' not in page


def test_root_is_the_public_page_even_when_signed_in(client, make_user):
    visitor = client.get("/").content.decode()
    assert "Sign in with Hack Club" in visitor
    # A visitor's sign-in button returns them to /home after Hack Club Auth.
    assert 'href="/api/v1/auth/login?next=%2Fhome"' in visitor

    client.force_login(make_user())
    page = client.get("/")
    assert page.status_code == 200, "no automatic redirect from /"
    html = page.content.decode()
    # Signed in: the same button skips signing in again and goes to /home.
    assert '<a class="cta" href="/home">Sign in with Hack Club</a>' in html
    assert "/api/v1/auth/login" not in html


def test_home_is_the_signed_in_home_page(client, make_user):
    # Visitors are sent to the public page.
    response = client.get("/home")
    assert response.status_code == 302 and response["Location"] == "/"
    assert client.get("/home/")["Location"] == "/home"

    user = make_user()
    Project.objects.create(user=user, name="Engine", description="A mechanical computer")
    client.force_login(user)
    page = client.get("/home").content.decode()
    assert "A mechanical computer" in page


def test_nav_home_link_depends_on_sign_in(client, make_user):
    assert b'<a href="/">Home</a>' in client.get("/shop/").content
    client.force_login(make_user())
    for url in ("/shop/", "/orders/", "/settings/", "/docs", "/"):
        assert b'href="/home"' in client.get(url).content, url
        assert b'<a href="/">Home</a>' not in client.get(url).content, url


def test_sign_in_lands_on_home_by_default(settings):
    assert settings.AUTH_POST_LOGIN_REDIRECT == "/home"


def test_rsvp_page_lives_at_rsvp(client, settings):
    settings.RSVP_URL = "https://rsvp.example/ysws"
    page = client.get("/rsvp").content.decode()
    assert "How it works" in page and "FAQ" in page and "What is YSWS?" in page
    assert page.count('href="https://rsvp.example/ysws"') == 2  # nav + hero buttons
    # Same layout as /: program title, tagline, a big button (RSVP here).
    assert '<h1 class="program-title">YSWS</h1>' in page
    assert "You Ship, We Ship." in page
    assert '<a class="cta" href="https://rsvp.example/ysws"' in page
    assert client.get("/rsvp/")["Location"] == "/rsvp"
    old = client.get("/landing/")
    assert old.status_code == 302 and old["Location"] == "/rsvp"


def test_root_and_rsvp_share_the_title_and_sections(client):
    root = client.get("/").content.decode()
    rsvp = client.get("/rsvp").content.decode()
    for section in ('<h1 class="program-title">', "How it works", "<h2>FAQ</h2>", "ft-col"):
        assert section in root and section in rsvp, section


def test_rsvp_url_is_read_from_the_environment():
    from config.env import Env

    assert Env({"RSVP_URL": "https://form.example/x"}).str("RSVP_URL") == "https://form.example/x"
    from django.conf import settings

    assert settings.RSVP_URL == ""  # defined (it used to be missing, so the env var was ignored)


def test_unknown_pages_get_the_custom_404(client):
    response = client.get("/this-page-does-not-exist")
    assert response.status_code == 404
    page = response.content.decode()
    assert "web/404.svg" in page  # the big jiggling 404
    assert '<a href="/">Go back to the YSWS home page</a>' in page
