"""Hack Club Auth OIDC sign-in: state, PKCE, nonce, claims and sessions."""

from __future__ import annotations

import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from django.conf import settings
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.audit.services import (
    AUTH_LOGIN_FAILED,
    AUTH_LOGIN_SUCCEEDED,
    AUTH_LOGOUT,
    AUTH_SIGNUP_BLOCKED,
)

TOKEN_URL = "https://auth.example.test/oauth/token"
JWKS_URL = "https://auth.example.test/oauth/discovery/keys"
CALLBACK_URI = "https://ysws.example.test/api/v1/auth/callback"


@pytest.fixture
def oidc(settings, respx_mock):
    settings.HACKCLUB_ISSUER = "https://auth.example.test"
    settings.HACKCLUB_CLIENT_ID = "test-client"
    settings.HACKCLUB_CLIENT_SECRET = "test-secret"
    settings.HACKCLUB_REDIRECT_URI = CALLBACK_URI
    settings.HACKCLUB_AUTHORIZATION_ENDPOINT = "https://auth.example.test/oauth/authorize"
    settings.HACKCLUB_TOKEN_ENDPOINT = TOKEN_URL
    settings.HACKCLUB_JWKS_URI = JWKS_URL

    key = RSAKey.generate_key(2048, parameters={"kid": "test-key"})
    respx_mock.get(JWKS_URL).mock(
        return_value=httpx.Response(200, json=KeySet([key]).as_dict(private=False))
    )

    class OIDC:
        signing_key = key

        def sign(self, claims: dict) -> str:
            return jwt.encode({"alg": "RS256", "kid": "test-key"}, claims, key)

        def expect(self, id_token: str, *, status_code: int = 200) -> None:
            respx_mock.post(TOKEN_URL).mock(
                return_value=httpx.Response(
                    status_code,
                    json={
                        "id_token": id_token,
                        "access_token": "at-never-logged",
                        "token_type": "Bearer",
                    },
                )
            )

        def expect_rejection(self, status_code: int = 400) -> None:
            respx_mock.post(TOKEN_URL).mock(
                return_value=httpx.Response(status_code, json={"error": "invalid_grant"})
            )

    return OIDC()


def _start(client) -> str:
    response = client.get("/api/v1/auth/login")
    assert response.status_code == 302
    return parse_qs(urlsplit(response["Location"]).query)["state"][0]


def _claims(client, **overrides) -> dict:
    now = int(time.time())
    claims = {
        "iss": settings.HACKCLUB_ISSUER,
        "aud": settings.HACKCLUB_CLIENT_ID,
        "sub": "hca_kid_1",
        "nonce": client.session["auth.nonce"],
        "exp": now + 300,
        "iat": now,
        "email": "Kid@Example.com",
        "name": "Kid Coder",
        "slack_id": "U123",
        "verification_status": "verified",
    }
    claims.update(overrides)
    return claims


def _finish(client, oidc, **overrides):
    state = _start(client)
    oidc.expect(oidc.sign(_claims(client, **overrides)))
    return client.get(f"/api/v1/auth/callback?code=code-123&state={state}")


@pytest.mark.django_db
def test_login_redirect_carries_state_nonce_and_pkce(client, oidc):
    response = client.get("/api/v1/auth/login")
    query = parse_qs(urlsplit(response["Location"]).query)

    assert response.status_code == 302
    assert query["response_type"] == ["code"]
    assert query["client_id"] == [settings.HACKCLUB_CLIENT_ID]
    assert query["redirect_uri"] == [CALLBACK_URI]
    assert {"openid", "address"} <= set(query["scope"][0].split(" "))
    assert query["state"] == [client.session["auth.state"]]
    assert query["nonce"] == [client.session["auth.nonce"]]
    assert query["code_challenge_method"] == ["S256"]
    assert 43 <= len(query["code_challenge"][0]) <= 128
    assert client.session["auth.verifier"]


@pytest.mark.django_db
def test_login_refuses_an_absolute_next(client, oidc):
    client.get("/api/v1/auth/login?next=https://evil.example/steal")
    assert client.session["auth.next"] == settings.AUTH_POST_LOGIN_REDIRECT


@pytest.mark.django_db
def test_login_keeps_a_relative_next(client, oidc):
    client.get("/api/v1/auth/login?next=/api/v1/users")
    assert client.session["auth.next"] == "/api/v1/users"


@pytest.mark.django_db
def test_callback_rejects_a_forged_state(client, oidc):
    _start(client)
    response = client.get("/api/v1/auth/callback?code=code-123&state=forged")

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_state"
    assert "_auth_user_id" not in client.session
    audit = AuditEvent.objects.get(action=AUTH_LOGIN_FAILED)
    assert audit.metadata["reason"] == "invalid_state"
    assert not User.objects.exists()


@pytest.mark.django_db
def test_callback_rejects_a_missing_state(client, oidc):
    response = client.get("/api/v1/auth/callback?code=code-123")
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_state"


@pytest.mark.django_db
def test_callback_rejects_a_replayed_state(client, oidc):
    state = _start(client)
    oidc.expect(oidc.sign(_claims(client)))
    first = client.get(f"/api/v1/auth/callback?code=code-123&state={state}")
    second = client.get(f"/api/v1/auth/callback?code=code-123&state={state}")

    assert first.status_code == 302
    assert second.status_code == 400
    assert second.json()["code"] == "invalid_state"


@pytest.mark.django_db
def test_callback_creates_the_account_and_opens_a_session(client, oidc):
    state = _start(client)
    oidc.expect(oidc.sign(_claims(client)))
    response = client.get(f"/api/v1/auth/callback?code=code-123&state={state}")

    assert response.status_code == 302
    assert response["Location"] == settings.AUTH_POST_LOGIN_REDIRECT

    user = User.objects.get()
    assert user.hca_id == "hca_kid_1"
    assert user.email == "kid@example.com", "email is normalised, never trusted as typed"
    assert user.display_name == "Kid Coder"
    assert user.slack_id == "U123"
    assert user.verification_status == "verified"
    assert user.is_eligible is True
    assert user.role == "user"
    assert user.has_usable_password() is False, "there is no local password"
    assert client.session["_auth_user_id"] == str(user.pk)

    audit = AuditEvent.objects.get(action=AUTH_LOGIN_SUCCEEDED)
    assert audit.actor == user
    assert audit.request_id == response["X-Request-ID"]


@pytest.mark.django_db
def test_second_sign_in_reuses_the_account_and_refreshes_profile(client, oidc):
    first = _finish(client, oidc)
    assert first.status_code == 302

    second = _finish(client, oidc, name="Kid Coder Renamed", email="kid@example.com")
    assert second.status_code == 302

    assert User.objects.count() == 1
    assert User.objects.get().display_name == "Kid Coder Renamed"


ADDRESS = {
    "street_address": "15 Falls Road",
    "locality": "Shelburne",
    "region": "VT",
    "postal_code": "05482",
    "country": "US",
}


@pytest.mark.django_db
def test_sign_in_stores_the_address_claim(client, oidc):
    response = _finish(client, oidc, address=ADDRESS)

    assert response.status_code == 302
    user = User.objects.get()
    assert user.address_street == "15 Falls Road"
    assert user.address_city == "Shelburne"
    assert user.address_region == "VT"
    assert user.address_postal_code == "05482"
    assert user.address_country == "US"
    assert user.address == "15 Falls Road, Shelburne, VT, 05482, US"


@pytest.mark.django_db
def test_a_login_without_the_address_claim_keeps_the_stored_address(client, oidc):
    _finish(client, oidc, address=ADDRESS)
    _finish(client, oidc)

    user = User.objects.get()
    assert user.address_street == "15 Falls Road"
    assert user.address_city == "Shelburne"


@pytest.mark.django_db
def test_callback_honours_a_relative_next(client, oidc):
    client.get("/api/v1/auth/login?next=/api/v1/users")
    # A second login replaces the pending state; the `next` must come from it.
    client.get("/api/v1/auth/login?next=/api/v1/users")
    state = client.session["auth.state"]
    oidc.expect(oidc.sign(_claims(client)))
    response = client.get(f"/api/v1/auth/callback?code=code-123&state={state}")

    assert response["Location"] == "/api/v1/users"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("override", "expected"),
    [
        ({"nonce": "not-the-nonce"}, "nonce_mismatch"),
        ({"iss": "https://evil.example.test"}, "issuer_mismatch"),
        ({"aud": "another-client"}, "audience_mismatch"),
        ({"azp": "another-client"}, "audience_mismatch"),
        ({"exp": 1}, "token_expired"),
        ({"sub": ""}, "missing_subject"),
        ({"sub": "x" * 500}, "missing_subject"),
    ],
)
def test_bad_claims_are_refused(client, oidc, override, expected):
    state = _start(client)
    oidc.expect(oidc.sign(_claims(client, **override)))
    response = client.get(f"/api/v1/auth/callback?code=code-123&state={state}")

    assert response.status_code == 400
    assert response.json()["code"] == expected
    assert not User.objects.exists()
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_token_signed_by_another_key_is_refused(client, oidc):
    other_key = RSAKey.generate_key(2048, parameters={"kid": "test-key"})
    state = _start(client)
    forged = jwt.encode({"alg": "RS256", "kid": "test-key"}, _claims(client), other_key)
    oidc.expect(forged)
    response = client.get(f"/api/v1/auth/callback?code=code-123&state={state}")

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_id_token"


@pytest.mark.django_db
def test_provider_error_response_is_refused(client, oidc):
    _start(client)
    response = client.get("/api/v1/auth/callback?error=access_denied&state=anything")

    assert response.status_code == 400
    assert response.json()["code"] == "provider_error"
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_token_endpoint_rejection_is_a_clean_400(client, oidc):
    state = _start(client)
    oidc.expect_rejection(400)
    response = client.get(f"/api/v1/auth/callback?code=code-123&state={state}")

    assert response.status_code == 400
    assert response.json()["code"] == "token_exchange_failed"
    assert not User.objects.exists()


@pytest.mark.django_db
def test_signups_can_be_disabled(client, oidc, settings):
    settings.ALLOW_SIGNUPS = False
    response = _finish(client, oidc)

    assert response.status_code == 403
    assert response.json()["code"] == "signup_disabled"
    assert not User.objects.exists()
    assert AuditEvent.objects.filter(action=AUTH_SIGNUP_BLOCKED).exists()


@pytest.mark.django_db
def test_existing_account_can_sign_in_while_signups_are_disabled(client, oidc, make_user, settings):
    make_user(email="kid@example.com", display_name="Kid Coder")
    User.objects.filter().update(hca_id="hca_kid_1")
    settings.ALLOW_SIGNUPS = False

    response = _finish(client, oidc)
    assert response.status_code == 302


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("state_kwargs", "code"),
    [
        ({"is_banned": True}, "account_banned"),
        ({"is_active": False}, "account_disabled"),
    ],
)
def test_banned_or_disabled_accounts_are_refused(client, oidc, make_user, state_kwargs, code):
    make_user(email="kid@example.com", display_name="Kid Coder", **state_kwargs)
    User.objects.filter().update(hca_id="hca_kid_1")

    response = _finish(client, oidc)

    assert response.status_code == 403
    assert response.json()["code"] == code
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_logout_flushes_the_session_and_is_audited(client, make_user):
    user = make_user()
    client.force_login(user)

    response = client.post("/api/v1/auth/logout")

    assert response.status_code == 204
    assert "_auth_user_id" not in client.session
    audit = AuditEvent.objects.get(action=AUTH_LOGOUT)
    assert audit.actor == user
    assert audit.request_id == response["X-Request-ID"]


@pytest.mark.django_db
def test_logout_requires_post(client, make_user):
    client.force_login(make_user())
    assert client.get("/api/v1/auth/logout").status_code == 405


@pytest.mark.django_db
def test_logout_requires_a_csrf_token(make_user):
    from django.test import Client

    strict = Client(enforce_csrf_checks=True)
    strict.force_login(make_user())
    assert strict.post("/api/v1/auth/logout").status_code == 403


@pytest.mark.django_db
def test_listed_reviewers_are_flagged_once(client, oidc, settings, make_user):
    from apps.accounts.models import User
    from apps.accounts.roles import set_reviewer
    from config.spec import parse_spec

    settings.YSWS = parse_spec(
        {
            "reviews": {
                "mode": "own",
                "stages": ["first_pass", "second_pass"],
                "reviewers": ["U123", "other@example.com"],
            }
        }
    )
    assert _finish(client, oidc).status_code == 302
    user = User.objects.get(hca_id="hca_kid_1")
    assert user.is_reviewer
    # An admin's later choice stands: the list isn't applied again. (Two
    # others review, so the pipeline stays staffed.)
    make_user(is_reviewer=True)
    make_user(is_reviewer=True)
    set_reviewer(actor=make_user(role="admin"), target=user, is_reviewer=False)
    client.logout()
    assert _finish(client, oidc).status_code == 302
    user.refresh_from_db()
    assert not user.is_reviewer


@pytest.mark.django_db
def test_unlisted_people_are_not_flagged(client, oidc, settings):
    from apps.accounts.models import User
    from config.spec import parse_spec

    settings.YSWS = parse_spec(
        {
            "reviews": {
                "mode": "own",
                "stages": ["first_pass", "second_pass"],
                "reviewers": ["U0NINE", "U0EIGHT"],
            }
        }
    )
    assert _finish(client, oidc).status_code == 302
    assert not User.objects.get(hca_id="hca_kid_1").is_reviewer
