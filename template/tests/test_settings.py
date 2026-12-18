"""The account menu, the settings page and returning there after reconnecting."""

from __future__ import annotations

from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest

from apps.hackatime import services as hackatime_services
from apps.hackatime.client import HackatimeError

pytestmark = pytest.mark.django_db


@pytest.fixture
def signed_in(client, make_user):
    user = make_user(
        display_name="Ada",
        slack_id="U42",
        address_street="1 Bean St",
        address_city="Java",
        address_country="ID",
    )
    client.force_login(user)
    return user


# -- account menu ----------------------------------------------------------------


def test_every_page_has_the_account_menu(client, signed_in):
    for url in ("/", "/shop/", "/orders/", "/settings/"):
        page = client.get(url).content.decode()
        assert 'id="acct-btn"' in page and 'aria-haspopup="menu"' in page, url
        assert 'href="/settings/"' in page
        assert 'action="/logout/"' in page
        assert "web/account.js" in page


def test_the_admin_entry_is_for_admins_only(client, signed_in, make_user):
    page = client.get("/").content.decode()
    assert '<a role="menuitem" href="/admin">Admin</a>' not in page

    client.force_login(make_user(role="admin"))
    page = client.get("/").content.decode()
    assert '<a role="menuitem" href="/admin">Admin</a>' in page
    # The admin panel pages carry the same menu.
    assert 'id="acct-btn"' in client.get("/admin").content.decode()


def test_visitors_get_a_login_link_instead(client):
    page = client.get("/shop/").content.decode()
    assert 'id="acct-btn"' not in page
    assert 'class="login"' in page


def test_logout_from_the_menu_still_signs_out(client, signed_in):
    response = client.post("/logout/")
    assert response.status_code == 302
    assert client.get("/settings/").status_code == 302


# -- settings page ----------------------------------------------------------------


def test_settings_needs_sign_in(client):
    response = client.get("/settings/")
    assert response.status_code == 302
    assert response["Location"].startswith("/api/v1/auth/login")


def test_settings_shows_the_saved_address_and_identity(client, signed_in):
    page = client.get("/settings/").content.decode()
    for text in ("1 Bean St", "Java", "ID", "Ada", "U42", signed_in.email):
        assert text in page, text
    assert "Not connected yet." in page  # no Hackatime account linked


def test_settings_without_an_address_says_so(client, make_user):
    client.force_login(make_user())
    assert "No address saved yet." in client.get("/settings/").content.decode()


def test_reconnect_buttons_come_back_to_settings(client, signed_in, settings):
    settings.HACKATIME_CLIENT_ID = "client-id"
    page = client.get("/settings/").content.decode()
    assert 'href="/api/v1/auth/login?next=%2Fsettings%2F"' in page
    assert 'href="/api/v1/hackatime/connect?next=%2Fsettings%2F"' in page


def test_hackatime_button_is_disabled_when_not_configured(client, signed_in, settings):
    settings.HACKATIME_CLIENT_ID = None
    page = client.get("/settings/").content.decode()
    assert "/api/v1/hackatime/connect" not in page
    assert "isn&#x27;t set up on this server" in page or "isn't set up on this server" in page


# -- Hackatime connect returns to the page that started it ---------------------------


def _start(client, next_path="/settings/"):
    response = client.get("/api/v1/hackatime/connect", {"next": next_path})
    state = parse_qs(urlparse(response["Location"]).query).get("state", [""])[0]
    return response, state


def test_connect_success_returns_to_settings(client, signed_in, settings):
    settings.HACKATIME_CLIENT_ID = "client-id"
    response, state = _start(client)
    assert response.status_code == 302 and "/oauth/authorize" in response["Location"]

    with patch.object(hackatime_services, "complete_connection") as complete:
        back = client.get("/api/v1/hackatime/callback", {"code": "c", "state": state})
    complete.assert_called_once()
    assert back.status_code == 302 and back["Location"] == "/settings/"
    assert "Hackatime is connected." in client.get("/settings/").content.decode()


def test_connect_failure_returns_to_settings_with_the_reason(client, signed_in, settings):
    settings.HACKATIME_CLIENT_ID = "client-id"
    _, state = _start(client)
    with patch.object(
        hackatime_services, "complete_connection", side_effect=HackatimeError("x", "nope")
    ):
        back = client.get("/api/v1/hackatime/callback", {"code": "c", "state": state})
    assert back["Location"] == "/settings/"
    assert "Hackatime connection failed." in client.get("/settings/").content.decode()


def test_connect_when_not_configured_returns_with_a_message(client, signed_in, settings):
    settings.HACKATIME_CLIENT_ID = None
    response, _ = _start(client)
    assert response["Location"] == "/settings/"
    assert "not configured" in client.get("/settings/").content.decode()


def test_connect_refuses_an_off_site_next(client, signed_in, settings):
    settings.HACKATIME_CLIENT_ID = "client-id"
    _, state = _start(client, next_path="https://evil.example/")
    with patch.object(hackatime_services, "complete_connection"):
        back = client.get("/api/v1/hackatime/callback", {"code": "c", "state": state})
    assert "evil.example" not in back["Location"]


def test_connect_without_next_keeps_the_old_behaviour(client, signed_in, settings):
    settings.HACKATIME_CLIENT_ID = None
    response = client.get("/api/v1/hackatime/connect")
    assert response.status_code == 503
    assert response.json()["code"] == "not_configured"


# -- profile picture (Cachet) ------------------------------------------------------


def test_avatar_comes_from_cachet_by_slack_id(make_user, settings):
    settings.CACHET_BASE_URL = "https://cachet.dunkirk.sh"
    assert make_user(slack_id="U062UG485EE").avatar_url == (
        "https://cachet.dunkirk.sh/users/U062UG485EE/r"
    )
    assert make_user(slack_id=None).avatar_url == ""  # no Slack ID: gradient circle
    settings.CACHET_BASE_URL = ""
    assert make_user(slack_id="U1").avatar_url == ""  # pictures turned off


def test_the_menu_button_shows_the_picture(client, make_user, settings):
    settings.CACHET_BASE_URL = "https://cachet.dunkirk.sh"
    client.force_login(make_user(slack_id="U062UG485EE"))
    page = client.get("/shop/").content.decode()
    assert '<img class="av-img" src="https://cachet.dunkirk.sh/users/U062UG485EE/r"' in page
    assert 'referrerpolicy="no-referrer"' in page

    client.force_login(make_user(slack_id=None))
    assert 'class="av-img"' not in client.get("/shop/").content.decode()


def test_the_csp_lets_the_picture_and_its_redirects_load(client):
    csp = client.get("/").headers["Content-Security-Policy"]
    img_src = next(part for part in csp.split(";") if part.strip().startswith("img-src"))
    for host in (
        "https://cachet.dunkirk.sh",
        "https://avatars.slack-edge.com",
        "https://l4-bucket.dunkirk.sh",
    ):
        assert host in img_src, host
