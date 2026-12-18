"""Phase 7 endpoints: admin data, profile info, impersonation, Slack, Airtable sync."""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest
from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db

ADMIN_URLS = [
    "/api/v1/admin/users",
    "/api/v1/admin/projects",
    "/api/v1/admin/ledger",
    "/api/v1/admin/summary",
]
PROFILE_INFO_URL = "/api/v1/profile-info"
SLACK_EVENTS_URL = "/api/v1/slack/events"
SLACK_INTERACTIVE_URL = "/api/v1/slack/interactive"


def _api(user=None):
    client = APIClient()
    if user is not None:
        client.force_login(user)
    return client


def _sign(secret: str, body: bytes) -> tuple[str, str]:
    timestamp = str(int(time.time()))
    base = f"v0:{timestamp}:{body.decode('utf-8', 'replace')}".encode()
    signature = "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()
    return timestamp, signature


# -- admin data ---------------------------------------------------------------


def test_admin_endpoints_require_admin(make_user):
    anonymous = _api()
    plain = _api(make_user())
    admin = _api(make_user(role="admin"))

    for url in ADMIN_URLS:
        assert anonymous.get(url).status_code == 403, url
        assert plain.get(url).status_code == 403, url
        assert admin.get(url).status_code == 200, url


def test_admin_summary_shape(make_user):
    admin = _api(make_user(role="admin"))
    body = admin.get("/api/v1/admin/summary").json()
    assert set(body) >= {"users", "projects", "ledger_entries", "projects_by_state"}
    assert body["users"] >= 1
    assert "results" in admin.get("/api/v1/admin/ledger").json()


# -- profile info -------------------------------------------------------------


def test_profile_info(make_user):
    user = make_user()
    disabled = make_user(is_active=False)

    assert _api().get(PROFILE_INFO_URL).status_code == 403
    assert _api(disabled).get(PROFILE_INFO_URL).status_code == 403

    body = _api(user).get(PROFILE_INFO_URL).json()
    assert body["hca_id"] == user.hca_id
    assert body["balance"] == 0
    assert body["project_count"] == 0


# -- impersonation ------------------------------------------------------------


def test_impersonation_auth_and_edge_cases(make_user):
    admin = make_user(role="admin")
    target = make_user()

    assert _api().post(f"/api/v1/users/{target.pk}/impersonate").status_code == 403
    assert _api(make_user()).post(f"/api/v1/users/{target.pk}/impersonate").status_code == 403

    self_response = _api(admin).post(f"/api/v1/users/{admin.pk}/impersonate")
    assert self_response.status_code == 400
    assert self_response.json()["code"] == "self_impersonation"

    assert _api(admin).post("/api/v1/users/999999/impersonate").status_code == 404


def test_impersonate_and_stop_flow(make_user):
    admin = make_user(role="admin")
    target = make_user()
    client = _api(admin)

    response = client.post(f"/api/v1/users/{target.pk}/impersonate")
    assert response.status_code == 200
    assert response.json()["hca_id"] == target.hca_id
    assert client.get("/api/v1/me").json()["hca_id"] == target.hca_id

    stop = client.post("/api/v1/impersonate/stop")
    assert stop.status_code == 200
    assert stop.json()["hca_id"] == admin.hca_id
    assert client.get("/api/v1/me").json()["hca_id"] == admin.hca_id


def test_impersonate_stop_when_not_impersonating(make_user):
    user = make_user()
    response = _api(user).post("/api/v1/impersonate/stop")
    assert response.status_code == 400
    assert response.json()["code"] == "not_impersonating"


# -- Slack --------------------------------------------------------------------


def test_slack_events_invalid_signature_returns_401():
    secret = "shh"
    body = json.dumps({"type": "event_callback"}).encode()
    with override_settings(SLACK_SIGNING_SECRET=secret):
        response = _api().post(
            SLACK_EVENTS_URL,
            data=body,
            content_type="application/json",
            HTTP_X_SLACK_REQUEST_TIMESTAMP=str(int(time.time())),
            HTTP_X_SLACK_SIGNATURE="v0=deadbeef",
        )
    assert response.status_code == 401


def test_slack_events_url_verification():
    secret = "shh"
    payload = {"type": "url_verification", "challenge": "abc123"}
    body = json.dumps(payload).encode()
    ts, sig = _sign(secret, body)
    with override_settings(SLACK_SIGNING_SECRET=secret):
        response = _api().post(
            SLACK_EVENTS_URL,
            data=body,
            content_type="application/json",
            HTTP_X_SLACK_REQUEST_TIMESTAMP=ts,
            HTTP_X_SLACK_SIGNATURE=sig,
        )
    assert response.status_code == 200
    assert response.json()["challenge"] == "abc123"


def test_slack_events_acknowledges_valid_event():
    secret = "shh"
    payload = {"type": "event_callback", "event": {"type": "message"}}
    body = json.dumps(payload).encode()
    ts, sig = _sign(secret, body)
    with override_settings(SLACK_SIGNING_SECRET=secret):
        response = _api().post(
            SLACK_EVENTS_URL,
            data=body,
            content_type="application/json",
            HTTP_X_SLACK_REQUEST_TIMESTAMP=ts,
            HTTP_X_SLACK_SIGNATURE=sig,
        )
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_slack_events_invalid_json_returns_400():
    secret = "shh"
    body = b"{not json"
    ts, sig = _sign(secret, body)
    with override_settings(SLACK_SIGNING_SECRET=secret):
        response = _api().post(
            SLACK_EVENTS_URL,
            data=body,
            content_type="application/json",
            HTTP_X_SLACK_REQUEST_TIMESTAMP=ts,
            HTTP_X_SLACK_SIGNATURE=sig,
        )
    assert response.status_code == 400
    assert response.json()["code"] == "invalid_json"


def test_slack_interactive_signature():
    secret = "shh"
    body = b"payload={}"
    with override_settings(SLACK_SIGNING_SECRET=secret):
        invalid = _api().post(
            SLACK_INTERACTIVE_URL,
            data=body,
            content_type="application/x-www-form-urlencoded",
            HTTP_X_SLACK_REQUEST_TIMESTAMP=str(int(time.time())),
            HTTP_X_SLACK_SIGNATURE="v0=deadbeef",
        )
        assert invalid.status_code == 401

    ts, sig = _sign(secret, body)
    with override_settings(SLACK_SIGNING_SECRET=secret):
        valid = _api().post(
            SLACK_INTERACTIVE_URL,
            data=body,
            content_type="application/x-www-form-urlencoded",
            HTTP_X_SLACK_REQUEST_TIMESTAMP=ts,
            HTTP_X_SLACK_SIGNATURE=sig,
        )
    assert valid.status_code == 200
    assert valid.json()["ok"] is True


def test_slack_disabled_signature_rejects_all():
    body = json.dumps({"type": "url_verification", "challenge": "x"}).encode()
    response = _api().post(
        SLACK_EVENTS_URL,
        data=body,
        content_type="application/json",
        HTTP_X_SLACK_REQUEST_TIMESTAMP=str(int(time.time())),
        HTTP_X_SLACK_SIGNATURE="v0=anything",
    )
    assert response.status_code == 401


# -- Airtable sync ------------------------------------------------------------


def test_sync_airtable_command():
    from io import StringIO

    out = StringIO()
    call_command("sync_airtable", stdout=out)
    assert "Synced 0 users" in out.getvalue()

    with override_settings(AIRTABLE_SYNC_ENABLED=True):
        out2 = StringIO()
        call_command("sync_airtable", stdout=out2)
        assert "Synced 0 users" in out2.getvalue()
