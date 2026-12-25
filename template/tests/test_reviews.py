"""Ship flow and Ari reviews: submission, webhook signatures, ledger credit."""

from __future__ import annotations

import hashlib
import hmac
import json
import time

import httpx
import pytest
from django.test import Client
from rest_framework.test import APIClient

from apps.audit.models import AuditEvent
from apps.audit.services import REVIEW_DECIDED, REVIEW_SUBMITTED
from apps.ledger.models import LedgerEntry
from apps.projects.models import HackatimeLink, Project, ProjectState
from apps.reviews.models import AriDelivery, Review, ReviewStatus

pytestmark = pytest.mark.django_db

GITHUB_BASE = "https://api.github.com/repos/kid/ship"
ARI_INGEST = "https://ari.example.test/api/ingest/prog-1"
WEBHOOK_URL = "/api/v1/webhooks/ari"
WEBHOOK_SECRET = "webhook-secret"


@pytest.fixture
def ari(settings, monkeypatch):
    settings.ARI_API_BASE = "https://ari.example.test"
    settings.ARI_PROGRAM_ID = "prog-1"
    settings.ARI_SIGNING_SECRET = "signing-secret"
    settings.ARI_WEBHOOK_SECRET = WEBHOOK_SECRET
    settings.ARI_WEBHOOK_TOLERANCE_SECONDS = 300
    settings.CURRENCY_PER_HOUR = 5
    settings.MAX_HOURS_PER_PROJECT = None
    # Tests must not resolve (or reach) the real GitHub host.
    monkeypatch.setattr("apps.integrations.github._assert_public_host", lambda host: None)


@pytest.fixture
def github(respx_mock):
    def _configure(*, languages=None, paths=None):
        respx_mock.get(GITHUB_BASE).mock(return_value=httpx.Response(200, json={"private": False}))
        respx_mock.get(f"{GITHUB_BASE}/languages").mock(
            return_value=httpx.Response(200, json=languages or {"Java": 1000})
        )
        respx_mock.get(url__startswith=f"{GITHUB_BASE}/git/trees/HEAD").mock(
            return_value=httpx.Response(
                200,
                json={
                    "tree": [
                        {"path": path, "type": "blob"}
                        for path in paths or ["src/Main.java", "src/Game.java", "src/World.java"]
                    ]
                },
            )
        )

    return _configure


def _api(user=None):
    client = APIClient()
    if user is not None:
        client.force_login(user)
    return client


def _project(user, **overrides):
    fields = {
        "user": user,
        "name": "Ship It",
        "description": "A Java game",
        "repo_url": "https://github.com/kid/ship",
        "demo_url": "https://ship.example.test",
        "total_seconds": 7200,
    }
    hackatime = overrides.pop("hackatime", ["ship"])
    fields.update(overrides)
    project = Project.objects.create(**fields)
    for name in hackatime:
        HackatimeLink.objects.create(project=project, user=user, name=name)
    return project


def _in_review(project, *, ari_id="ari_1"):
    project.mark_submitted()
    project.save()
    return Review.objects.create(project=project, ari_id=ari_id, status=ReviewStatus.PENDING)


def _post_webhook(
    payload,
    *,
    delivery_id="d-1",
    timestamp=None,
    secret=WEBHOOK_SECRET,
    tampered=False,
):
    body = json.dumps(payload).encode("utf-8")
    sent_at = str(int(timestamp if timestamp is not None else time.time()))
    signed = f"{sent_at}.{delivery_id}.".encode() + body
    signature = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    if tampered:
        signature = "0" * 64
    return Client().post(
        WEBHOOK_URL,
        data=body,
        content_type="application/json",
        HTTP_X_ARI_TIMESTAMP=sent_at,
        HTTP_X_ARI_DELIVERY_ID=delivery_id,
        HTTP_X_ARI_SIGNATURE=signature,
    )


def _decision(project, event, *, ari_id="ari_1", minutes=None):
    payload = {
        "event": event,
        "external_id": str(project.pk),
        "id": ari_id,
        "decision": event.removeprefix("review."),
    }
    if minutes is not None:
        payload["review"] = {"approved_minutes": minutes}
    return payload


# -- ship flow ---------------------------------------------------------------


def test_owner_ships_a_ready_project(ari, github, respx_mock, make_user):
    user = make_user(slack_id="U123")
    project = _project(user)
    github()
    ingest = respx_mock.post(ARI_INGEST).mock(
        return_value=httpx.Response(200, json={"status": "accepted", "id": "ari_1"})
    )

    response = _api(user).post(f"/api/v1/projects/{project.pk}/ship/")

    assert response.status_code == 200, response.json()
    assert response.json()["state"] == ProjectState.IN_REVIEW.value
    assert response.json()["review"]["ari_id"] == "ari_1"

    project.refresh_from_db()
    assert project.state == ProjectState.IN_REVIEW.value
    assert Review.objects.filter(project=project, status=ReviewStatus.PENDING).exists()
    assert AuditEvent.objects.filter(action=REVIEW_SUBMITTED).exists()

    sent = ingest.calls[-1].request
    expected = hmac.new(b"signing-secret", sent.content, hashlib.sha256).hexdigest()
    assert sent.headers["x-ari-signature"] == expected
    payload = json.loads(sent.content)
    assert payload["external_id"] == str(project.pk)
    assert payload["demo_url"] == "https://ship.example.test"
    assert payload["hackatime_projects"] == ["ship"]
    assert payload["maker"]["slack_id"] == "U123"


def test_failed_project_check_holds_the_project(ari, github, respx_mock, make_user, settings):
    settings.LANG_REQUIRED = ("Java",)
    settings.LANG_MIN_RATIO = 0.9
    user = make_user(slack_id="U123")
    project = _project(user)
    github(languages={"JavaScript": 1000}, paths=["app.js"])
    ingest = respx_mock.post(ARI_INGEST)

    response = _api(user).post(f"/api/v1/projects/{project.pk}/ship/")

    assert response.status_code == 200
    assert response.json()["state"] == ProjectState.NEEDS_CHECKPOINT.value
    assert response.json()["check"]["status"] == "fail"
    project.refresh_from_db()
    assert project.state == ProjectState.NEEDS_CHECKPOINT.value
    assert not Review.objects.filter(project=project).exists()
    assert not ingest.called, "a failing project is never sent to Ari"


def test_ship_is_owner_only(ari, make_user):
    owner = make_user(slack_id="U1")
    other = make_user(slack_id="U2")
    project = _project(owner)

    assert _api(other).post(f"/api/v1/projects/{project.pk}/ship/").status_code == 403
    assert _api().post(f"/api/v1/projects/{project.pk}/ship/").status_code == 403
    assert _api(other).post("/api/v1/projects/999999/ship/").status_code == 404
    project.refresh_from_db()
    assert project.state == ProjectState.DRAFT.value


def test_ship_reports_missing_ari_fields(ari, github, make_user):
    user = make_user(slack_id="U123")
    project = _project(user, demo_url="")
    github()

    response = _api(user).post(f"/api/v1/projects/{project.pk}/ship/")

    assert response.status_code == 409
    assert response.json()["code"] == "incomplete_submission"
    assert response.json()["fields"] == ["demo_url"]


def test_a_pending_project_cannot_be_shipped_twice(ari, github, respx_mock, make_user):
    user = make_user(slack_id="U123")
    project = _project(user)
    github()
    respx_mock.post(ARI_INGEST).mock(
        return_value=httpx.Response(200, json={"status": "accepted", "id": "ari_1"})
    )

    assert _api(user).post(f"/api/v1/projects/{project.pk}/ship/").status_code == 200
    second = _api(user).post(f"/api/v1/projects/{project.pk}/ship/")

    assert second.status_code == 409
    assert second.json()["code"] == "already_in_review"


# -- webhook -----------------------------------------------------------------


def test_approved_webhook_records_time_in_the_ledger(ari, make_user):
    user = make_user(slack_id="U123")
    project = _project(user, total_seconds=6 * 3600)
    review = _in_review(project)

    response = _post_webhook(_decision(project, "review.approved", minutes=300))

    assert response.status_code == 200, response.json()
    assert response.json()["handled"] is True

    project.refresh_from_db()
    review.refresh_from_db()
    assert project.state == ProjectState.APPROVED.value
    assert review.status == ReviewStatus.APPROVED
    assert review.approved_seconds == 300 * 60
    assert review.decided_at is not None

    entry = LedgerEntry.objects.get(project=project)
    assert entry.user == user
    assert entry.seconds == 5 * 3600
    assert entry.amount == 25
    assert AuditEvent.objects.filter(action=REVIEW_DECIDED).exists()


def test_duplicate_delivery_is_ignored(ari, make_user):
    user = make_user(slack_id="U123")
    project = _project(user)
    _in_review(project)
    payload = _decision(project, "review.approved", minutes=60)

    assert _post_webhook(payload).status_code == 200
    replay = _post_webhook(payload)

    assert replay.status_code == 200
    assert replay.json()["duplicate"] is True
    assert LedgerEntry.objects.filter(project=project).count() == 1
    assert AriDelivery.objects.count() == 1


def test_a_second_approval_does_not_pay_twice(ari, make_user):
    user = make_user(slack_id="U123")
    project = _project(user)
    _in_review(project)
    payload = _decision(project, "review.approved", minutes=300)

    assert _post_webhook(payload, delivery_id="d-1").status_code == 200
    assert _post_webhook(payload, delivery_id="d-2").status_code == 200

    assert LedgerEntry.objects.filter(project=project).count() == 1


def test_decision_for_an_older_submission_is_ignored(ari, make_user):
    user = make_user(slack_id="U123")
    project = _project(user)
    _in_review(project, ari_id="ari_2")

    response = _post_webhook(
        _decision(project, "review.approved", ari_id="ari_1", minutes=60), delivery_id="d-3"
    )

    assert response.status_code == 200
    assert response.json()["handled"] is False
    project.refresh_from_db()
    assert project.state == ProjectState.IN_REVIEW.value
    assert not LedgerEntry.objects.exists()


def test_bad_signature_is_refused(ari, make_user):
    user = make_user(slack_id="U123")
    project = _project(user)
    _in_review(project)

    response = _post_webhook(_decision(project, "review.approved", minutes=60), tampered=True)

    assert response.status_code == 401
    project.refresh_from_db()
    assert project.state == ProjectState.IN_REVIEW.value
    assert not LedgerEntry.objects.exists()


def test_stale_timestamp_is_refused(ari, make_user):
    user = make_user(slack_id="U123")
    project = _project(user)
    _in_review(project)

    response = _post_webhook(
        _decision(project, "review.approved", minutes=60), timestamp=time.time() - 600
    )

    assert response.status_code == 401
    assert not LedgerEntry.objects.exists()


def test_changes_webhook_sends_the_project_back(ari, make_user):
    user = make_user(slack_id="U123")
    project = _project(user)
    _in_review(project)

    response = _post_webhook(_decision(project, "review.changes"))

    assert response.status_code == 200
    project.refresh_from_db()
    assert project.state == ProjectState.NEEDS_CHECKPOINT.value
    assert not LedgerEntry.objects.exists()


def test_rejected_webhook_rejects_the_project(ari, make_user):
    user = make_user(slack_id="U123")
    project = _project(user)
    _in_review(project)

    assert _post_webhook(_decision(project, "review.rejected")).status_code == 200
    project.refresh_from_db()
    assert project.state == ProjectState.REJECTED.value


def test_unknown_project_is_acknowledged(ari):
    payload = {"event": "review.approved", "external_id": "999999", "id": "ari_9"}

    response = _post_webhook(payload)

    assert response.status_code == 200, "Ari must not retry a delivery we cannot route"
    assert response.json()["handled"] is False


def test_webhook_requires_configuration(ari, settings, make_user):
    settings.ARI_WEBHOOK_SECRET = None
    user = make_user(slack_id="U123")
    project = _project(user)
    _in_review(project)

    response = _post_webhook(_decision(project, "review.approved", minutes=60))

    assert response.status_code == 503
    assert not LedgerEntry.objects.exists()


# -- verification switch -------------------------------------------------------


def test_unverified_accounts_cannot_ship_when_verification_is_required(
    ari, github, respx_mock, make_user, settings
):
    settings.REQUIRE_VERIFICATION = True
    user = make_user(slack_id="U123", is_eligible=False)
    project = _project(user)
    ingest = respx_mock.post(ARI_INGEST)

    response = _api(user).post(f"/api/v1/projects/{project.pk}/ship/")

    assert response.status_code == 403
    assert response.json()["code"] == "not_verified"
    assert not ingest.called
    project.refresh_from_db()
    assert project.state == ProjectState.DRAFT.value


def test_verified_accounts_ship_when_verification_is_required(
    ari, github, respx_mock, make_user, settings
):
    settings.REQUIRE_VERIFICATION = True
    user = make_user(slack_id="U123", is_eligible=True)
    project = _project(user)
    github()
    respx_mock.post(ARI_INGEST).mock(
        return_value=httpx.Response(200, json={"status": "accepted", "id": "ari_1"})
    )
    assert _api(user).post(f"/api/v1/projects/{project.pk}/ship/").status_code == 200


def test_verification_switch_from_setup_overrides_the_env(
    ari, github, respx_mock, make_user, settings
):
    settings.REQUIRE_VERIFICATION = False
    admin = make_user(role="admin")
    saved = _api(admin).patch(
        "/api/v1/setup", {"values": {"require_verification": True}}, format="json"
    )
    assert saved.status_code == 200, saved.json()
    assert _api().get("/api/v1/session").json()["rules"]["require_verification"] is True

    user = make_user(slack_id="U123", is_eligible=False)
    project = _project(user)
    response = _api(user).post(f"/api/v1/projects/{project.pk}/ship/")
    assert response.status_code == 403
    assert response.json()["code"] == "not_verified"
