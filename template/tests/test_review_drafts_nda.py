"""Server-side review drafts and the reviewers' NDA check."""

from __future__ import annotations

import datetime as dt

import httpx
import pytest
from django.utils import timezone

from apps.reviewing.models import ReviewDraft, ReviewPass
from config.spec import parse_spec
from tests.test_own_reviews import _api, _do, _open_pass, _project, _ship, _spec, own, people  # noqa: F401

pytestmark = pytest.mark.django_db
NDA = "https://nda.example.test"


def _claim(user, review_pass):
    response = _api(user).post(f"/api/v1/review/passes/{review_pass.pk}/claim")
    assert response.status_code == 200, response.json()


# -- drafts -------------------------------------------------------------------------------


def test_a_draft_follows_the_reviewer_to_another_device(own, people):  # noqa: F811
    project = _project(people["maker"])
    _ship(project)
    fraud = _open_pass(project, "fraud")
    _claim(people["fraud"], fraud)
    url = f"/api/v1/review/passes/{fraud.pk}/draft"
    saved = _api(people["fraud"]).put(url, {"notes": "Looks legit", "hours": "7.5"}, format="json")
    assert saved.status_code == 200, saved.json()

    # A second client (another device) for the same reviewer sees it...
    other_device = _api(people["fraud"]).get(url).json()["draft"]
    assert other_device["notes"] == "Looks legit" and other_device["hours"] == "7.5"
    # ...and nobody else does.
    assert _api(people["first"]).get(url).json()["draft"] is None


def test_drafts_need_the_claim_and_go_away_after_a_decision(own, people):  # noqa: F811
    project = _project(people["maker"])
    _ship(project)
    fraud = _open_pass(project, "fraud")
    url = f"/api/v1/review/passes/{fraud.pk}/draft"
    assert _api(people["fraud"]).put(url, {"notes": "x"}, format="json").status_code == 409
    _claim(people["fraud"], fraud)
    _api(people["fraud"]).put(url, {"notes": "x"}, format="json")
    _api(people["fraud"]).post(
        f"/api/v1/review/passes/{fraud.pk}/decide", {"decision": "approve"}, format="json"
    )
    assert not ReviewDraft.objects.exists()


def test_closing_the_tab_saves_the_draft_then_releases(own, people):  # noqa: F811
    project = _project(people["maker"])
    _ship(project)
    fraud = _open_pass(project, "fraud")
    _claim(people["fraud"], fraud)
    response = _api(people["fraud"]).post(
        f"/api/v1/review/passes/{fraud.pk}/release",
        {"draft": {"notes": "half written"}},
        format="json",
    )
    assert response.status_code == 200
    assert ReviewPass.objects.get(pk=fraud.pk).status == "open"
    assert ReviewDraft.objects.get().data == {"notes": "half written"}
    # Back later (any device): reclaim and the draft is there.
    _claim(people["fraud"], fraud)
    draft = _api(people["fraud"]).get(f"/api/v1/review/passes/{fraud.pk}/draft").json()
    assert draft["draft"]["notes"] == "half written"


def test_drafts_expire_and_can_be_turned_off(own, people):  # noqa: F811
    own.YSWS = parse_spec(_spec(reviews={"mode": "own", "draft_minutes": 30}))
    project = _project(people["maker"])
    _ship(project)
    fraud = _open_pass(project, "fraud")
    _claim(people["fraud"], fraud)
    url = f"/api/v1/review/passes/{fraud.pk}/draft"
    _api(people["fraud"]).put(url, {"notes": "old"}, format="json")
    ReviewDraft.objects.update(updated_at=timezone.now() - dt.timedelta(minutes=31))
    assert _api(people["fraud"]).get(url).json()["draft"] is None
    assert not ReviewDraft.objects.exists()

    own.YSWS = parse_spec(_spec(reviews={"mode": "own", "draft_minutes": 0}))
    assert _api(people["fraud"]).put(url, {"notes": "x"}, format="json").status_code == 404


def test_drafts_are_size_limited(own, people):  # noqa: F811
    project = _project(people["maker"])
    _ship(project)
    fraud = _open_pass(project, "fraud")
    _claim(people["fraud"], fraud)
    response = _api(people["fraud"]).put(
        f"/api/v1/review/passes/{fraud.pk}/draft", {"notes": "x" * 6000}, format="json"
    )
    assert response.status_code == 400


# -- NDA ------------------------------------------------------------------------------------


@pytest.fixture
def nda(own, respx_mock):  # noqa: F811
    own.YSWS = parse_spec(_spec(reviews={"mode": "own", "require_nda": True}))
    own.NDA_API_BASE = NDA
    return respx_mock


def _status(respx_mock, info, status_code=200, status="signed"):
    return respx_mock.get(f"{NDA}/api/v1/nda_status/{info}").mock(
        return_value=httpx.Response(status_code, json={"status": status})
    )


def test_reviewers_need_a_signed_nda(nda, make_user):
    signed = make_user(is_reviewer=True, slack_id="USIGNED1")
    unsigned = make_user(is_reviewer=True, slack_id="UNOPE111", email="nope@example.com")
    _status(nda, "USIGNED1")
    _status(nda, "UNOPE111", status="not_signed")
    _status(nda, "nope%40example.com", status="not_signed")

    assert _api(signed).get("/api/v1/review/queue").status_code == 200
    refused = _api(unsigned).get("/api/v1/review/queue")
    assert refused.status_code == 403
    assert refused.json()["detail"].startswith("Sign the current Hack Club NDA")

    from django.test import Client

    browser = Client()
    browser.force_login(unsigned)
    assert browser.get("/review").status_code == 403


def test_email_is_tried_when_the_slack_id_has_no_signature(nda, make_user):
    reviewer = make_user(is_reviewer=True, slack_id="UOTHER11", email="Rev@Example.com")
    _status(nda, "UOTHER11", status="not_signed")
    by_email = _status(nda, "rev%40example.com")  # emails are stored lower-case
    assert _api(reviewer).get("/api/v1/review/queue").status_code == 200
    assert by_email.called


def test_answers_are_cached(nda, make_user):
    reviewer = make_user(is_reviewer=True, slack_id="UCACHED1")
    route = _status(nda, "UCACHED1")
    for _ in range(3):
        assert _api(reviewer).get("/api/v1/review/queue").status_code == 200
    assert route.call_count == 1


def test_the_check_fails_closed_when_the_service_is_down(nda, make_user):
    reviewer = make_user(is_reviewer=True, slack_id="UDOWN111")
    _status(nda, "UDOWN111", status_code=429)
    response = _api(reviewer).get("/api/v1/review/queue")
    assert response.status_code == 503
    assert response.json()["code"] == "nda_unavailable"


def test_no_check_unless_the_program_asks_for_it(own, people, respx_mock):  # noqa: F811
    assert _api(people["first"]).get("/api/v1/review/queue").status_code == 200
    assert not respx_mock.calls


def test_unsigned_reviewers_cannot_read_people_or_projects(nda, people, make_user):  # noqa: F811
    # The NDA gate covers every reviewer-wide read, not only the review API:
    # an unsigned reviewer can't list accounts (emails, Slack IDs) or see
    # other participants' projects.
    _status(nda, people["first"].email, status="not_signed")
    maker = people["maker"]
    project = _project(maker)
    api = _api(people["first"])
    assert api.get("/api/v1/review/queue").status_code == 403
    assert api.get("/api/v1/users").status_code == 403
    assert api.get(f"/api/v1/users/{maker.pk}").status_code == 404
    assert api.get("/api/v1/projects/").json()["results"] == []
    assert api.get(f"/api/v1/projects/{project.pk}/").status_code == 404


def test_signed_reviewers_see_projects_but_not_the_people_directory(nda, people):  # noqa: F811
    _status(nda, people["first"].email)
    project = _project(people["maker"])
    api = _api(people["first"])
    assert project.pk in [p["id"] for p in api.get("/api/v1/projects/").json()["results"]]
    assert api.get("/api/v1/users").status_code == 403


def test_reviewers_are_not_cleared_while_the_nda_service_is_down(nda, people):  # noqa: F811
    _status(nda, people["first"].email, status_code=503)
    project = _project(people["maker"])
    assert _api(people["first"]).get(f"/api/v1/projects/{project.pk}/").status_code == 404
