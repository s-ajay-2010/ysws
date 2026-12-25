"""The organizer setup console: access, live overrides, validation and first-run admin."""

from __future__ import annotations

import pytest
from django.test import Client
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.program import services
from apps.program.conf import live
from apps.program.models import ProgramConfig
from apps.shop.models import ShopItem
from tests.test_oauth import _finish, oidc  # noqa: F401  (fixture)


def _api(user=None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_authenticate(user)
    return client


@pytest.fixture
def admin(make_user):
    return make_user(role="admin")


# -- access ----------------------------------------------------------------------


@pytest.mark.django_db
def test_setup_is_closed_to_visitors_and_participants(make_user):
    assert _api().get("/api/v1/setup").status_code == 403
    assert _api(make_user()).get("/api/v1/setup").status_code == 403
    assert (
        _api(make_user()).patch("/api/v1/setup", {"values": {}}, format="json").status_code == 403
    )


@pytest.mark.django_db
def test_admin_sees_every_section_field_and_checklist(admin):
    data = _api(admin).get("/api/v1/setup").json()
    assert [s["key"] for s in data["sections"]][:3] == ["program", "currency", "rules"]
    keys = {f["key"] for f in data["fields"]}
    assert {"name", "currency_per_hour", "lang_required", "hackclub_client_secret"} <= keys
    assert data["links"]["hackclub_callback"].endswith("/api/v1/auth/callback")
    assert {item["key"] for item in data["checklist"]} >= {"program", "signin", "admin"}


@pytest.mark.django_db
def test_status_is_public_and_says_who_may_edit(admin):
    data = _api().get("/api/v1/setup/status").json()
    assert data["can_edit"] is False and data["admin_exists"] is True
    assert _api(admin).get("/api/v1/setup/status").json()["can_edit"] is True


# -- live overrides ----------------------------------------------------------------


@pytest.mark.django_db
def test_saved_values_override_the_env_at_once(admin, settings):
    settings.CURRENCY_PER_HOUR = 5
    response = _api(admin).patch(
        "/api/v1/setup",
        {
            "values": {
                "name": "Hardware Hack",
                "currency_name": "Bolts",
                "currency_symbol": "BLT",
                "currency_per_hour": 12,
                "lang_required": "Rust, C",
                "lang_min_ratio": 0.5,
                "source_extensions": ["rs", ".c"],
            }
        },
        format="json",
    )
    assert response.status_code == 200, response.json()
    assert live.PROGRAM.name == "Hardware Hack"
    assert live.PROGRAM.currency_symbol == "BLT"
    assert live.CURRENCY_PER_HOUR == 12
    assert live.LANG_REQUIRED == ("Rust", "C")
    assert live.SOURCE_EXTENSIONS == (".rs", ".c")

    session = _api().get("/api/v1/session").json()
    assert session["program"]["name"] == "Hardware Hack"
    assert session["rules"]["currency_per_hour"] == 12
    assert session["rules"]["lang_required"] == ["Rust", "C"]


@pytest.mark.django_db
def test_null_resets_a_value_to_the_env_default(admin, settings):
    settings.CURRENCY_PER_HOUR = 5
    _api(admin).patch("/api/v1/setup", {"values": {"currency_per_hour": 9}}, format="json")
    assert live.CURRENCY_PER_HOUR == 9
    _api(admin).patch("/api/v1/setup", {"values": {"currency_per_hour": None}}, format="json")
    assert live.CURRENCY_PER_HOUR == 5


@pytest.mark.django_db
def test_bad_values_are_refused_together_and_nothing_is_saved(admin):
    response = _api(admin).patch(
        "/api/v1/setup",
        {
            "values": {
                "slug": "Not A Slug",
                "currency_per_hour": 0,
                "lang_min_ratio": 2,
                "contact_email": "nope",
                "made_up": 1,
            }
        },
        format="json",
    )
    assert response.status_code == 400
    assert set(response.json()["errors"]) == {
        "slug",
        "currency_per_hour",
        "lang_min_ratio",
        "contact_email",
        "made_up",
    }
    assert not ProgramConfig.objects.filter(values__has_key="slug").exists()


@pytest.mark.django_db
def test_rules_must_make_sense_together(admin):
    response = _api(admin).patch(
        "/api/v1/setup",
        {"values": {"lang_min_ratio": 0.5, "lang_required": [], "min_source_files": 3}},
        format="json",
    )
    assert response.status_code == 400
    assert set(response.json()["errors"]) >= {"lang_min_ratio", "min_source_files"}

    response = _api(admin).patch(
        "/api/v1/setup",
        {"values": {"lang_required": ["Java"], "lang_capped": ["java"]}},
        format="json",
    )
    assert "lang_capped" in response.json()["errors"]


# -- credentials --------------------------------------------------------------------


@pytest.mark.django_db
def test_secrets_are_write_only_and_encrypted_at_rest(admin, settings):
    from cryptography.fernet import Fernet

    settings.FIELD_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]
    _api(admin).patch(
        "/api/v1/setup",
        {"values": {"hackclub_client_id": "cid", "hackclub_client_secret": "s3cr3t-value"}},
        format="json",
    )
    assert live.HACKCLUB_CLIENT_SECRET == "s3cr3t-value"
    data = _api(admin).get("/api/v1/setup").json()
    secret = next(f for f in data["fields"] if f["key"] == "hackclub_client_secret")
    assert secret["value"] is None and secret["is_set"] is True
    assert "s3cr3t-value" not in str(data)

    raw = ProgramConfig.objects.values_list("secret_blob", flat=True).get()
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SELECT secret_blob FROM program_programconfig")
        stored = cursor.fetchone()[0]
    assert "s3cr3t-value" in raw and "s3cr3t-value" not in stored

    env = _api(admin).get("/api/v1/setup/env").content.decode()
    assert "s3cr3t-value" not in env
    assert "# HACKCLUB_CLIENT_SECRET=  (set)" in env
    assert "HACKCLUB_CLIENT_ID='cid'" in env


@pytest.mark.django_db
def test_site_url_derives_the_callback_urls(admin):
    _api(admin).patch(
        "/api/v1/setup", {"values": {"site_url": "https://api.my-ysws.dev/"}}, format="json"
    )
    assert live.HACKCLUB_REDIRECT_URI == "https://api.my-ysws.dev/api/v1/auth/callback"
    assert live.HACKATIME_REDIRECT_URI == "https://api.my-ysws.dev/api/v1/hackatime/callback"


# -- first run ------------------------------------------------------------------------


@pytest.mark.django_db
def test_setup_code_unlocks_setup_until_an_admin_exists(settings):
    settings.SETUP_CODE = None
    code = services.new_setup_code()
    client = APIClient()
    assert client.post("/api/v1/setup/unlock", {"code": "wrong"}, format="json").status_code == 403
    assert client.get("/api/v1/setup").status_code == 403
    assert client.post("/api/v1/setup/unlock", {"code": code}, format="json").status_code == 200
    assert client.get("/api/v1/setup").status_code == 200
    assert (
        client.patch("/api/v1/setup", {"values": {"name": "First Run"}}, format="json").status_code
        == 200
    )


@pytest.mark.django_db
def test_unlock_is_refused_once_an_admin_exists(admin, settings):
    settings.SETUP_CODE = "let-me-in"
    response = APIClient().post("/api/v1/setup/unlock", {"code": "let-me-in"}, format="json")
    assert response.status_code == 409


@pytest.mark.django_db
def test_unlocked_session_loses_access_once_an_admin_exists(make_user, settings):
    settings.SETUP_CODE = "let-me-in"
    client = APIClient()
    client.post("/api/v1/setup/unlock", {"code": "let-me-in"}, format="json")
    make_user(role="admin")
    assert client.get("/api/v1/setup").status_code == 403


@pytest.mark.django_db
def test_first_sign_in_from_the_unlocked_browser_becomes_admin(oidc, settings):  # noqa: F811
    settings.SETUP_CODE = "let-me-in"
    client = Client()
    assert (
        client.post(
            "/api/v1/setup/unlock", {"code": "let-me-in"}, content_type="application/json"
        ).status_code
        == 200
    )
    assert _finish(client, oidc).status_code == 302
    user = User.objects.get()
    assert user.role == "admin" and user.is_superuser and user.is_staff
    assert ProgramConfig.objects.get().admin_claimed_at is not None
    assert AuditEvent.objects.filter(action="account.role_changed").exists()


@pytest.mark.django_db
def test_sign_in_without_unlocking_never_makes_an_admin(oidc):  # noqa: F811
    client = Client()
    _finish(client, oidc)
    assert User.objects.get().role == "user"


# -- your frontend -------------------------------------------------------------------


@pytest.mark.django_db
def test_frontend_origins_get_cors_csrf_and_post_login_redirects(admin, oidc):  # noqa: F811
    _api(admin).patch(
        "/api/v1/setup",
        {
            "values": {
                "frontend_origins": ["https://my-ysws.dev/"],
                "frontend_url": "https://my-ysws.dev/dashboard",
            }
        },
        format="json",
    )
    client = Client(enforce_csrf_checks=True)
    response = client.get("/api/v1/session", HTTP_ORIGIN="https://my-ysws.dev")
    assert response["Access-Control-Allow-Origin"] == "https://my-ysws.dev"
    assert response["Access-Control-Allow-Credentials"] == "true"
    other = client.get("/api/v1/session", HTTP_ORIGIN="https://evil.example")
    assert "Access-Control-Allow-Origin" not in other

    client.get("/api/v1/auth/login?next=https://my-ysws.dev/projects")
    assert client.session["auth.next"] == "https://my-ysws.dev/projects"
    client.get("/api/v1/auth/login?next=https://evil.example/")
    assert client.session["auth.next"] == "https://my-ysws.dev/dashboard"


@pytest.mark.django_db
def test_origins_must_be_bare_origins(admin):
    response = _api(admin).patch(
        "/api/v1/setup", {"values": {"frontend_origins": ["my-ysws.dev/path"]}}, format="json"
    )
    assert response.status_code == 400


# -- shop ------------------------------------------------------------------------------


@pytest.mark.django_db
def test_admin_stocks_and_opens_the_shop_from_setup(admin):
    api = _api(admin)
    created = api.post(
        "/api/v1/setup/shop-items",
        {"name": "Sticker", "price": 20, "stock": 50, "is_active": True},
        format="json",
    )
    assert created.status_code == 201, created.json()
    item_id = created.json()["id"]
    assert (
        api.patch(f"/api/v1/setup/shop-items/{item_id}", {"price": 25}, format="json").json()[
            "price"
        ]
        == 25
    )
    assert ShopItem.objects.get().stock == 50

    assert api.patch("/api/v1/setup", {"shop_open": True}, format="json").json()["shop"]["open"]
    assert _api().get("/api/v1/session").json()["shop_open"] is True

    assert api.delete(f"/api/v1/setup/shop-items/{item_id}").status_code == 204
    assert not ShopItem.objects.exists()


@pytest.mark.django_db
def test_participants_cannot_touch_shop_items(make_user):
    response = _api(make_user()).post(
        "/api/v1/setup/shop-items", {"name": "Free", "price": 1}, format="json"
    )
    assert response.status_code == 403
