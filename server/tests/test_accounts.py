"""Builder accounts: Hack Club sign-in, the NDA gate, and generation history."""

from __future__ import annotations

import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from django.test import Client
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey

from forge.models import Account, Generation
from tests.conftest import NDA, signed_in_client
from tests.test_builder import _bp, _post

pytestmark = pytest.mark.django_db
TEAM = ["U0REVIEW1", "U0REVIEW2"]
ISSUER = "https://auth.example.test"


# -- the gate ---------------------------------------------------------------------------


def test_everything_needs_a_signed_in_account():
    anonymous = Client(enforce_csrf_checks=True)
    config = anonymous.get("/api/config").json()
    assert config["account"] is None
    for method, url in (
        ("post", "/api/validate"),
        ("post", "/api/download"),
        ("get", "/api/generations"),
        ("get", "/api/github/login"),
        ("get", "/api/github/me"),
        ("post", "/api/github/create"),
    ):
        response = _post(anonymous, url, {}) if method == "post" else anonymous.get(url)
        assert response.status_code == 401, url
        assert response.json()["code"] == "signin_required"


def _nda(respx_mock, info, status="signed", code=200):
    return respx_mock.get(f"{NDA}/api/v1/nda_status/{info}").mock(
        return_value=httpx.Response(code, json={"status": status})
    )


def test_organizers_need_a_signed_nda(settings, account, respx_mock):
    settings.BUILDER_REQUIRE_NDA = True
    _nda(respx_mock, "UORG0001", "not_signed")
    _nda(respx_mock, "org%40example.com", "not_signed")
    client = signed_in_client(account)
    assert client.get("/api/config").json()["nda"]["signed"] is False
    response = _post(client, "/api/validate", {"blueprint": _bp()})
    assert response.status_code == 403 and response.json()["code"] == "nda_required"


def test_a_signed_nda_opens_the_builder(settings, account, respx_mock):
    settings.BUILDER_REQUIRE_NDA = True
    _nda(respx_mock, "UORG0001")
    client = signed_in_client(account)
    assert client.get("/api/config").json()["nda"]["signed"] is True
    assert _post(client, "/api/validate", {"blueprint": _bp()}).status_code == 200


def test_the_nda_gate_fails_closed(settings, account, respx_mock):
    settings.BUILDER_REQUIRE_NDA = True
    _nda(respx_mock, "UORG0001", code=500)
    response = _post(signed_in_client(account), "/api/validate", {"blueprint": _bp()})
    assert response.status_code == 503 and response.json()["code"] == "nda_unavailable"


# -- Hack Club Auth ---------------------------------------------------------------------------


@pytest.fixture
def hca(settings, respx_mock):
    settings.HACKCLUB_ISSUER = ISSUER
    settings.HACKCLUB_CLIENT_ID = "builder-client"
    settings.HACKCLUB_CLIENT_SECRET = "builder-secret"  # noqa: S105
    settings.BUILDER_APP_URL = "/"
    key = RSAKey.generate_key(2048, parameters={"kid": "k1"})
    respx_mock.get(f"{ISSUER}/.well-known/openid-configuration").mock(
        return_value=httpx.Response(
            200,
            json={
                "authorization_endpoint": f"{ISSUER}/oauth/authorize",
                "token_endpoint": f"{ISSUER}/oauth/token",
                "jwks_uri": f"{ISSUER}/oauth/jwks",
            },
        )
    )
    respx_mock.get(f"{ISSUER}/oauth/jwks").mock(
        return_value=httpx.Response(200, json=KeySet([key]).as_dict(private=False))
    )

    def finish(client, **claims_override):
        start = client.get("/api/auth/login")
        assert start.status_code == 302
        query = parse_qs(urlsplit(start["Location"]).query)
        assert query["code_challenge_method"] == ["S256"]
        now = int(time.time())
        claims = {
            "iss": ISSUER,
            "aud": "builder-client",
            "sub": "hca_org_42",
            "nonce": query["nonce"][0],
            "iat": now,
            "exp": now + 300,
            "email": "Lead@Example.com",
            "name": "Lead Organizer",
            "slack_id": "ULEAD0001",
        }
        claims.update(claims_override)
        token = jwt.encode({"alg": "RS256", "kid": "k1"}, claims, key)
        respx_mock.post(f"{ISSUER}/oauth/token").mock(
            return_value=httpx.Response(200, json={"id_token": token, "access_token": "at"})
        )
        return client.get(f"/api/auth/callback?code=c&state={query['state'][0]}")

    return finish


def test_signing_in_creates_one_account_per_person(hca):
    client = Client()
    response = hca(client)
    assert response.status_code == 302 and response["Location"] == "/?signin=ok"
    account = Account.objects.get()
    assert (account.hca_sub, account.email, account.name, account.slack_id) == (
        "hca_org_42",
        "lead@example.com",
        "Lead Organizer",
        "ULEAD0001",
    )
    assert client.get("/api/config").json()["account"]["name"] == "Lead Organizer"

    hca(Client(), name="Lead Renamed")
    assert Account.objects.count() == 1
    assert Account.objects.get().name == "Lead Renamed"


def test_forged_or_foreign_tokens_are_refused(hca):
    assert hca(Client(), aud="someone-else")["Location"] == "/?signin=failed"
    assert hca(Client(), nonce="replayed")["Location"] == "/?signin=failed"
    assert hca(Client(), iss="https://evil.example")["Location"] == "/?signin=failed"
    assert not Account.objects.exists()


def test_callback_refuses_a_forged_state(hca):
    client = Client()
    client.get("/api/auth/login")
    assert client.get("/api/auth/callback?code=c&state=forged").status_code == 400


def test_sign_out(client):
    assert _post(client, "/api/auth/logout", {}).status_code == 200
    assert client.get("/api/config").json()["account"] is None


def test_dev_login_only_in_debug(settings):
    settings.BUILDER_DEV_LOGIN = False
    assert _post(Client(enforce_csrf_checks=True), "/api/auth/dev-login", {}).status_code == 404
    settings.BUILDER_DEV_LOGIN = True
    client = Client(enforce_csrf_checks=True)
    assert _post(client, "/api/auth/dev-login", {}).status_code == 200
    assert client.get("/api/config").json()["account"]["name"] == "Dev Organizer"


# -- history ---------------------------------------------------------------------------------


def test_downloads_are_listed_and_reopenable(client, account):
    assert _post(client, "/api/download", {"blueprint": _bp()}).status_code == 200
    listed = client.get("/api/generations").json()["generations"]
    assert len(listed) == 1
    item = listed[0]
    assert item["kind"] == "zip" and item["program_name"] == "Pixel Forge"
    assert item["review_mode"] == "own"
    full = client.get(f"/api/generations/{item['id']}").json()
    assert full["blueprint"]["program"]["name"] == "Pixel Forge"


def test_history_is_private_and_deletable(client, account, db):
    _post(client, "/api/download", {"blueprint": _bp()})
    generation = Generation.objects.get()
    other = signed_in_client(Account.objects.create(hca_sub="someone-else"))
    assert other.get("/api/generations").json()["generations"] == []
    assert other.get(f"/api/generations/{generation.pk}").status_code == 404

    token = client.get("/api/config").json()["csrf_token"]
    deleted = client.delete(f"/api/generations/{generation.pk}", HTTP_X_CSRFTOKEN=token)
    assert deleted.status_code == 200
    assert not Generation.objects.exists()


def test_reviewer_nda_needs_the_service_url(client, settings):
    settings.NDA_API_BASE = ""
    bp = _bp(
        reviews={
            "mode": "own",
            "stages": ["fraud", "first_pass", "second_pass"],
            "require_nda": True,
            "reviewers": TEAM,
        }
    )
    data = _post(client, "/api/validate", {"blueprint": bp}).json()
    assert any(e.startswith("reviews.nda_api_base") for e in data["errors"])
    bp["reviews"]["nda_api_base"] = "https://nda.example.org"
    data = _post(client, "/api/validate", {"blueprint": bp}).json()
    assert data["ok"], data["errors"]
    assert data["ysws"]["env"]["NDA_API_BASE"] == "https://nda.example.org"
    assert "nda_api_base" not in data["ysws"]["reviews"]
    assert json.dumps(data["ysws"]).count("require_nda") == 1


def test_avatar_comes_from_the_picture_claim_or_slack(account, settings):
    settings.CACHET_BASE_URL = "https://cachet.example.test"
    assert account.avatar_url == "https://cachet.example.test/users/UORG0001/r"
    account.picture = "https://images.example.test/me.png"
    assert account.avatar_url == "https://images.example.test/me.png"
    account.picture = "javascript:alert(1)"
    assert account.avatar_url.startswith("https://cachet")


def test_deployed_nda_gate_fails_closed_without_a_service_url(settings, account):
    settings.DEBUG = False
    settings.BUILDER_REQUIRE_NDA = True
    settings.NDA_API_BASE = ""
    response = _post(signed_in_client(account), "/api/validate", {"blueprint": _bp()})
    assert response.status_code == 503


def test_supabase_urls_are_cleaned_for_the_pooler():
    from builder_site.settings import _postgres

    config = _postgres(
        "postgres://postgres.ref:pw@aws-0-us-east-1.pooler.supabase.com:6543/postgres"
        "?sslmode=require&supa=base-pooler.x"
    )
    assert config["ENGINE"] == "django.db.backends.postgresql"
    assert config["PORT"] == 6543 and config["CONN_MAX_AGE"] == 0
    assert config["DISABLE_SERVER_SIDE_CURSORS"] is True
    assert config["OPTIONS"]["prepare_threshold"] is None
    assert "supa" not in config["OPTIONS"]


def test_nda_endpoint_url_is_accepted_as_the_base(client, settings):
    bp = _bp(
        reviews={
            "mode": "own",
            "stages": ["fraud", "first_pass", "second_pass"],
            "require_nda": True,
            "nda_api_base": "https://nda.example.org/api/v1/nda_status/",
        }
    )
    data = _post(client, "/api/validate", {"blueprint": bp}).json()
    assert data["ysws"]["env"]["NDA_API_BASE"] == "https://nda.example.org"


# -- drafts follow the account ---------------------------------------------------------


def _send(client, method, body=None):
    token = client.get("/api/config").json()["csrf_token"]
    return client.generic(
        method,
        "/api/draft",
        data=json.dumps(body) if body is not None else "",
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )


def test_a_draft_follows_the_account_to_another_device(account):
    laptop, phone = signed_in_client(account), signed_in_client(account)
    assert laptop.get("/api/draft").json() == {"draft": None}
    saved = _send(laptop, "PUT", {"blueprint": {"program": {"name": "Pixel Forge"}}, "base": None})
    assert saved.status_code == 200
    draft = phone.get("/api/draft").json()["draft"]
    assert draft["blueprint"]["program"]["name"] == "Pixel Forge" and draft["updated_at"]
    assert _send(phone, "DELETE").json() == {"draft": None}
    assert laptop.get("/api/draft").json() == {"draft": None}


def test_drafts_are_private_and_checked(account):
    other = Account.objects.create(hca_sub="hca-other", email="other@example.com")
    _send(
        signed_in_client(other), "PUT", {"blueprint": {"program": {"name": "Secret"}}, "base": None}
    )
    mine = signed_in_client(account)
    assert mine.get("/api/draft").json() == {"draft": None}
    assert _send(mine, "PUT", {"blueprint": "nope"}).status_code == 400
    big = {"blueprint": {"x": "a" * 300_000}}
    assert _send(mine, "PUT", big).status_code == 400
    assert Client(enforce_csrf_checks=True).get("/api/draft").status_code == 401
    # Without the CSRF token, a save is refused.
    raw = mine.put("/api/draft", data="{}", content_type="application/json")
    assert raw.status_code == 403


def test_a_save_from_a_stale_copy_gets_the_server_copy_to_merge(account):
    laptop, phone = signed_in_client(account), signed_in_client(account)
    first = _send(laptop, "PUT", {"blueprint": {"v": 1}, "base": None}).json()["draft"]
    # The phone saves on top of that.
    second = _send(phone, "PUT", {"blueprint": {"v": 2}, "base": first["updated_at"]})
    assert second.status_code == 200
    # The laptop still thinks it's building on the first copy: refused, with the phone's.
    stale = _send(laptop, "PUT", {"blueprint": {"v": 3}, "base": first["updated_at"]})
    assert stale.status_code == 409 and stale.json()["code"] == "conflict"
    assert stale.json()["draft"]["blueprint"] == {"v": 2}
    # Merged and sent again on top of the phone's copy, it goes through.
    latest = stale.json()["draft"]["updated_at"]
    merged = _send(laptop, "PUT", {"blueprint": {"v": 23}, "base": latest})
    assert merged.status_code == 200
    # Saving as if there were no copy, when there is one, is a conflict too.
    assert _send(phone, "PUT", {"blueprint": {"v": 9}, "base": None}).status_code == 409
