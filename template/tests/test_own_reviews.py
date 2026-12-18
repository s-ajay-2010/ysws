"""Own review pipeline, payout multipliers, events and reviewer pay (ysws.json)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.hackatime.models import HackatimeAccount
from apps.ledger.models import LedgerEntry, PayoutEvent
from apps.projects.models import HackatimeLink, Project, ProjectState
from apps.reviewing.models import PassStatus, ReviewPass
from apps.reviews.models import Review
from config.spec import SpecError, parse_spec

pytestmark = pytest.mark.django_db

HOUR = 3600


def _spec(**overrides) -> dict:
    spec = {
        "reviews": {"mode": "own", "stages": ["fraud", "first_pass", "second_pass"]},
        "reviewer_pay": {"enabled": True, "per_review": 2},
        "multipliers": {
            "quality": {"enabled": True, "min": 0.5, "max": 2, "default": 1},
            "first_ship": {"enabled": False},
            "streak": {"enabled": False},
            "events": True,
        },
    }
    spec.update(overrides)
    return spec


@pytest.fixture
def own(settings, monkeypatch):
    settings.YSWS = parse_spec(_spec())
    settings.CURRENCY_PER_HOUR = 10
    settings.MAX_HOURS_PER_PROJECT = None
    # No real GitHub calls: the check falls back to Hackatime/none.
    monkeypatch.setattr("apps.projects.services._from_github", lambda project: ({}, [], "skipped"))
    return settings


def _api(user=None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_login(user)
    return client


def _project(user, seconds=10 * HOUR, **extra) -> Project:
    project = Project.objects.create(
        user=user,
        name=extra.pop("name", "Pixel Weather"),
        description="An e-ink weather station",
        repo_url=extra.pop("repo_url", f"https://github.com/u{user.pk}/pixel-weather"),
        demo_url="https://pixel.example.test",
        total_seconds=seconds,
        **extra,
    )
    HackatimeLink.objects.create(project=project, user=user, name=f"pw-{project.pk}")
    return project


@pytest.fixture
def people(make_user):
    return {
        "maker": make_user(slack_id="U1"),
        "fraud": make_user(is_reviewer=True),
        "first": make_user(is_reviewer=True),
        "second": make_user(is_reviewer=True),
    }


def _ship(project):
    response = _api(project.user).post(f"/api/v1/projects/{project.pk}/ship/")
    assert response.status_code == 200, response.json()
    return response


def _open_pass(project, stage):
    return ReviewPass.objects.get(project=project, stage=stage)


def _do(reviewer, review_pass, **decision):
    api = _api(reviewer)
    claimed = api.post(f"/api/v1/review/passes/{review_pass.pk}/claim")
    assert claimed.status_code == 200, claimed.json()
    return api.post(
        f"/api/v1/review/passes/{review_pass.pk}/decide",
        {"decision": "approve", **decision},
        format="json",
    )


# -- the spec ---------------------------------------------------------------------


def test_spec_validation_lists_every_problem():
    with pytest.raises(SpecError) as caught:
        parse_spec(
            {
                "reviews": {"mode": "own", "stages": ["fraud", "first_pass", "nope"]},
                "multipliers": {"quality": {"enabled": True, "min": 2, "max": 1}},
                "events": [{"name": "x", "starts_at": "2026-01-02", "ends_at": "2026-01-01"}],
                "env": {"lower": 1},
            }
        )
    text = str(caught.value)
    for fragment in (
        "unknown stage",
        "first_pass and second_pass",
        "min can't be above",
        "end after",
        "environment variable",
    ):
        assert fragment in text


def test_stage_order_is_the_programs_choice(own, people):
    own.YSWS = parse_spec(
        _spec(reviews={"mode": "own", "stages": ["first_pass", "fraud", "second_pass"]})
    )
    project = _project(people["maker"])
    _ship(project)
    passes = list(ReviewPass.objects.filter(project=project).order_by("position"))
    assert [p.stage for p in passes] == ["first_pass", "fraud", "second_pass"]
    assert [p.status for p in passes] == [PassStatus.OPEN, PassStatus.WAITING, PassStatus.WAITING]


# -- the pipeline -------------------------------------------------------------------


def test_ship_goes_through_fraud_first_and_second_pass_then_pays(own, people):
    project = _project(people["maker"])
    _ship(project)
    project.refresh_from_db()
    assert project.state == ProjectState.IN_REVIEW
    assert Review.objects.get(project=project).ari_id == ""

    assert _do(people["fraud"], _open_pass(project, "fraud")).status_code == 200
    assert (
        _do(
            people["first"],
            _open_pass(project, "first_pass"),
            approved_seconds=8 * HOUR,
            quality=1.5,
        ).status_code
        == 200
    )
    response = _do(
        people["second"],
        _open_pass(project, "second_pass"),
        approved_seconds=6 * HOUR,
        quality=1.25,
        notes="Lovely",
    )
    assert response.status_code == 200, response.json()

    project.refresh_from_db()
    assert project.state == ProjectState.APPROVED
    credit = LedgerEntry.objects.get(project=project, kind="ship")
    # The last approving pass decides: 6 h x 10 x 1.25.
    assert credit.seconds == 6 * HOUR
    assert credit.amount == 75
    assert credit.multiplier == Decimal("1.2500")
    assert credit.details["parts"] == [{"name": "Quality score", "multiplier": 1.25}]
    pay = LedgerEntry.objects.filter(kind="review_pay")
    assert pay.count() == 3 and all(e.amount == 2 for e in pay)


def test_first_and_second_pass_need_two_different_reviewers(own, people):
    own.YSWS = parse_spec(_spec(reviews={"mode": "own", "stages": ["first_pass", "second_pass"]}))
    project = _project(people["maker"])
    _ship(project)
    assert _do(people["first"], _open_pass(project, "first_pass")).status_code == 200

    second = _open_pass(project, "second_pass")
    refused = _api(people["first"]).post(f"/api/v1/review/passes/{second.pk}/claim")
    assert refused.status_code == 403
    assert refused.json()["code"] == "not_eligible"
    queue = _api(people["first"]).get("/api/v1/review/queue").json()
    assert second.pk not in [p["id"] for p in queue]
    assert _do(people["second"], second).status_code == 200


def test_nobody_reviews_their_own_project(own, people, make_user):
    maker = make_user(is_reviewer=True, slack_id="U9")
    project = _project(maker)
    _ship(project)
    first = _open_pass(project, "fraud")
    assert _api(maker).post(f"/api/v1/review/passes/{first.pk}/claim").status_code == 403
    assert _api(maker).get("/api/v1/review/queue").json() == []


def test_only_the_open_pass_can_be_claimed(own, people):
    project = _project(people["maker"])
    _ship(project)
    waiting = _open_pass(project, "second_pass")
    response = _api(people["second"]).post(f"/api/v1/review/passes/{waiting.pk}/claim")
    assert response.status_code == 409


def test_a_claim_expires_and_someone_else_can_take_it(own, people):
    project = _project(people["maker"])
    _ship(project)
    fraud = _open_pass(project, "fraud")
    assert _api(people["fraud"]).post(f"/api/v1/review/passes/{fraud.pk}/claim").status_code == 200
    assert _api(people["first"]).post(f"/api/v1/review/passes/{fraud.pk}/claim").status_code == 409
    ReviewPass.objects.filter(pk=fraud.pk).update(
        claimed_at=timezone.now() - dt.timedelta(minutes=61)
    )
    assert _api(people["first"]).post(f"/api/v1/review/passes/{fraud.pk}/claim").status_code == 200


def test_changes_end_the_round_and_a_reship_starts_a_new_one(own, people):
    project = _project(people["maker"])
    _ship(project)
    _do(people["fraud"], _open_pass(project, "fraud"))
    response = _do(
        people["first"], _open_pass(project, "first_pass"), decision="changes", notes="Add a README"
    )
    assert response.status_code == 200
    project.refresh_from_db()
    assert project.state == ProjectState.NEEDS_CHECKPOINT
    assert project.reviewer_notes == "Add a README"
    assert ReviewPass.objects.get(project=project, round=1, stage="second_pass").status == "skipped"
    assert not LedgerEntry.objects.filter(kind="ship").exists()

    _ship(project)
    assert ReviewPass.objects.filter(project=project, round=2).count() == 3


def test_fraud_rejection_rejects_the_project(own, people):
    project = _project(people["maker"])
    _ship(project)
    assert _do(people["fraud"], _open_pass(project, "fraud"), decision="reject").status_code == 200
    project.refresh_from_db()
    assert project.state == ProjectState.REJECTED


def test_fraud_check_cannot_request_changes(own, people):
    project = _project(people["maker"])
    _ship(project)
    response = _do(people["fraud"], _open_pass(project, "fraud"), decision="changes")
    assert response.status_code == 400


def test_approved_hours_and_quality_are_bounded(own, people):
    own.YSWS = parse_spec(_spec(reviews={"mode": "own", "stages": ["first_pass", "second_pass"]}))
    project = _project(people["maker"], seconds=2 * HOUR)
    _ship(project)
    first = _open_pass(project, "first_pass")
    too_many = _do(people["first"], first, approved_seconds=3 * HOUR)
    assert too_many.status_code == 400 and "approved_seconds" in too_many.json()["errors"]
    bad_quality = _api(people["first"]).post(
        f"/api/v1/review/passes/{first.pk}/decide",
        {"decision": "approve", "quality": 5},
        format="json",
    )
    assert bad_quality.status_code == 400 and "quality" in bad_quality.json()["errors"]


def test_participants_cannot_use_the_reviewer_api(own, people):
    assert _api(people["maker"]).get("/api/v1/review/queue").status_code == 403
    assert _api().get("/api/v1/review/queue").status_code == 403


def test_reviewer_api_is_off_when_reviews_go_to_ari(settings, people):
    settings.YSWS = parse_spec({"reviews": {"mode": "ari"}})
    assert _api(people["first"]).get("/api/v1/review/queue").status_code == 404


def test_the_panel_opens_for_reviewers_only(own, people):
    from django.test import Client

    client = Client()
    assert client.get("/review").status_code == 302
    client.force_login(people["maker"])
    assert client.get("/review").status_code == 403
    client.force_login(people["first"])
    page = client.get("/review")
    assert page.status_code == 200 and b"reviewing/panel.js" in page.content


def test_claims_can_be_shorter_than_an_hour(own, people):
    own.YSWS = parse_spec(_spec(reviews={"mode": "own", "claim_minutes": 15, "draft_minutes": 90}))
    project = _project(people["maker"])
    _ship(project)
    fraud = _open_pass(project, "fraud")
    assert _api(people["fraud"]).post(f"/api/v1/review/passes/{fraud.pk}/claim").status_code == 200
    ReviewPass.objects.filter(pk=fraud.pk).update(
        claimed_at=timezone.now() - dt.timedelta(minutes=10)
    )
    assert _api(people["first"]).post(f"/api/v1/review/passes/{fraud.pk}/claim").status_code == 409
    ReviewPass.objects.filter(pk=fraud.pk).update(
        claimed_at=timezone.now() - dt.timedelta(minutes=16)
    )
    assert _api(people["first"]).post(f"/api/v1/review/passes/{fraud.pk}/claim").status_code == 200

    config = _api(people["second"]).get("/api/v1/review/config").json()
    assert config["claim_minutes"] == 15 and config["draft_minutes"] == 90


def test_releasing_hands_the_review_back_at_once(own, people):
    project = _project(people["maker"])
    _ship(project)
    fraud = _open_pass(project, "fraud")
    api = _api(people["fraud"])
    assert api.post(f"/api/v1/review/passes/{fraud.pk}/claim").status_code == 200
    # Only the holder can release it.
    assert (
        _api(people["first"]).post(f"/api/v1/review/passes/{fraud.pk}/release").status_code == 409
    )
    assert api.post(f"/api/v1/review/passes/{fraud.pk}/release").status_code == 200
    assert _api(people["first"]).post(f"/api/v1/review/passes/{fraud.pk}/claim").status_code == 200


def test_claim_and_draft_times_are_bounded():
    with pytest.raises(SpecError) as caught:
        parse_spec({"reviews": {"claim_minutes": 2, "draft_minutes": -1}})
    assert "claim_minutes" in str(caught.value) and "draft_minutes" in str(caught.value)
    with pytest.raises(SpecError):
        parse_spec({"reviews": {"claim_minutes": 7.5}})


# -- fraud flags ---------------------------------------------------------------------


def test_fraud_flags_are_raised_at_ship_time(own, people, make_user):
    from cryptography.fernet import Fernet

    own.FIELD_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]
    maker = people["maker"]
    HackatimeAccount.objects.create(user=maker, access_token="t", trust_level="red")
    other = make_user()
    _project(other, repo_url="https://github.com/shared/repo", name="Theirs")
    project = _project(
        maker, seconds=40 * HOUR, repo_url="https://github.com/shared/repo", source_files=2
    )
    _ship(project)
    codes = {f["code"] for f in Review.objects.get(project=project).flags}
    assert {"hours_per_day", "hackatime_trust", "shared_repo"} <= codes
    queue = _api(people["fraud"]).get("/api/v1/review/queue?stage=fraud").json()
    assert {f["code"] for f in queue[0]["flags"]} == codes


def test_hours_per_source_file_flag(own, people):
    from apps.reviewing.fraud import compute_flags

    project = _project(people["maker"], seconds=30 * HOUR, source_files=2)
    Project.objects.filter(pk=project.pk).update(created_at=timezone.now() - dt.timedelta(days=30))
    project.refresh_from_db()
    codes = [f["code"] for f in compute_flags(project)]
    assert "hours_per_file" in codes and "hours_per_day" not in codes


# -- multipliers and events -----------------------------------------------------------


def _approve_through(project, people):
    for stage in ("fraud", "first_pass", "second_pass"):
        assert (
            _do(
                people[{"fraud": "fraud", "first_pass": "first", "second_pass": "second"}[stage]],
                _open_pass(project, stage),
            ).status_code
            == 200
        )


def test_first_ship_and_streak_bonuses(own, people):
    own.YSWS = parse_spec(
        _spec(
            reviewer_pay={"enabled": False},
            multipliers={
                "quality": {"enabled": False},
                "first_ship": {"enabled": True, "multiplier": 2},
                "streak": {"enabled": True, "step": 0.25, "max": 1.5},
            },
        )
    )
    maker = people["maker"]
    amounts = []
    for i in range(4):
        project = _project(maker, seconds=HOUR, name=f"P{i}")
        _ship(project)
        _approve_through(project, people)
        amounts.append(LedgerEntry.objects.get(project=project, kind="ship").amount)
    # 1 h x 10: first ship x2, then streaks of 1, 2, 3 (capped at 1.5).
    assert amounts == [20, 13, 15, 15]


def test_events_multiply_ship_payouts_and_reviewer_pay_separately(own, people):
    now = timezone.now()
    PayoutEvent.objects.create(
        name="Double weekend",
        starts_at=now - dt.timedelta(hours=1),
        ends_at=now + dt.timedelta(days=1),
        ship_multiplier=Decimal("2"),
        reviewer_multiplier=Decimal("3"),
    )
    PayoutEvent.objects.create(
        name="Over",
        starts_at=now - dt.timedelta(days=3),
        ends_at=now - dt.timedelta(days=2),
        ship_multiplier=Decimal("5"),
    )
    project = _project(people["maker"], seconds=HOUR)
    _ship(project)
    _approve_through(project, people)
    credit = LedgerEntry.objects.get(project=project, kind="ship")
    assert credit.amount == 20  # 1 h x 10 x quality 1 x event 2
    assert {p["name"] for p in credit.details["parts"]} == {"Quality score", "Double weekend"}
    assert {e.amount for e in LedgerEntry.objects.filter(kind="review_pay")} == {6}


def test_events_are_ignored_when_the_program_turned_them_off(own, people):
    own.YSWS = parse_spec(_spec(multipliers={"quality": {"enabled": False}, "events": False}))
    now = timezone.now()
    PayoutEvent.objects.create(
        name="Double",
        starts_at=now - dt.timedelta(hours=1),
        ends_at=now + dt.timedelta(hours=1),
        ship_multiplier=2,
    )
    project = _project(people["maker"], seconds=HOUR)
    _ship(project)
    _approve_through(project, people)
    assert LedgerEntry.objects.get(project=project, kind="ship").amount == 10


def test_ari_approvals_get_the_multipliers_too(settings, make_user):
    from apps.ledger.services import credit_ship

    settings.YSWS = parse_spec(
        {
            "reviews": {"mode": "ari"},
            "multipliers": {"first_ship": {"enabled": True, "multiplier": 1.5}},
        }
    )
    settings.CURRENCY_PER_HOUR = 10
    settings.MAX_HOURS_PER_PROJECT = None
    user = make_user()
    entry = credit_ship(user=user, project=_project(user), seconds=2 * HOUR)
    assert entry.amount == 30


def test_admins_manage_events_and_anyone_sees_the_payout_rules(own, people, make_user):
    admin = make_user(role="admin")
    now = timezone.now()
    body = {
        "name": "Launch week",
        "starts_at": (now + dt.timedelta(days=1)).isoformat(),
        "ends_at": (now + dt.timedelta(days=8)).isoformat(),
        "ship_multiplier": "1.5",
        "reviewer_multiplier": "2",
    }
    assert (
        _api(people["first"]).post("/api/v1/admin/payout-events", body, format="json").status_code
        == 403
    )
    created = _api(admin).post("/api/v1/admin/payout-events", body, format="json")
    assert created.status_code == 201, created.json()
    bad = _api(admin).patch(
        f"/api/v1/admin/payout-events/{created.json()['id']}",
        {"ends_at": (now - dt.timedelta(days=1)).isoformat()},
        format="json",
    )
    assert bad.status_code == 400

    info = _api().get("/api/v1/payouts").json()
    assert info["review_mode"] == "own"
    assert info["review_stages"] == ["fraud", "first_pass", "second_pass"]
    assert info["multipliers"]["quality"]["enabled"] is True
    assert info["events"][0]["name"] == "Launch week" and info["events"][0]["running"] is False


def test_spec_events_are_loaded_on_migrate(settings):
    from apps.ledger.events import load_spec_events

    settings.YSWS = parse_spec(
        {
            "multipliers": {"events": True},
            "events": [
                {
                    "name": "Summer",
                    "starts_at": "2027-06-01T00:00:00Z",
                    "ends_at": "2027-06-08T00:00:00Z",
                    "ship_multiplier": 1.5,
                }
            ],
        }
    )
    load_spec_events()
    load_spec_events()
    event = PayoutEvent.objects.get()
    assert event.name == "Summer" and event.ship_multiplier == Decimal("1.5")
