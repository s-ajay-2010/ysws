"""Custom review stages, ship fields and ordered payout blocks (ysws.json)."""

from __future__ import annotations

import pytest

from apps.ledger.models import LedgerEntry
from apps.projects.models import ProjectState
from apps.reviewing.models import ReviewPass
from apps.reviews.models import Review
from config.spec import SpecError, parse_spec
from tests.test_own_reviews import (  # noqa: F401  (fixtures)
    HOUR,
    _api,
    _do,
    _open_pass,
    _project,
    _ship,
    _spec,
    own,
    people,
)

pytestmark = pytest.mark.django_db

DEMO = {"key": "demo_call", "label": "Demo call", "kind": "check", "admins_only": True}


# -- custom stages ------------------------------------------------------------------------


def test_custom_stages_run_in_order_with_their_rules(own, people, make_user):  # noqa: F811
    own.YSWS = parse_spec(
        _spec(reviews={"mode": "own", "stages": ["first_pass", DEMO, "second_pass"]})
    )
    admin = make_user(role="admin")
    project = _project(people["maker"])
    _ship(project)
    assert [p.stage for p in ReviewPass.objects.filter(project=project).order_by("position")] == [
        "first_pass",
        "demo_call",
        "second_pass",
    ]
    assert _do(people["first"], _open_pass(project, "first_pass")).status_code == 200

    demo = _open_pass(project, "demo_call")
    refused = _api(people["second"]).post(f"/api/v1/review/passes/{demo.pk}/claim")
    assert refused.status_code == 403 and "admins" in refused.json()["detail"]
    queue = _api(people["second"]).get("/api/v1/review/queue").json()
    assert demo.pk not in [p["id"] for p in queue]

    # A check stage clears or rejects; no "changes".
    api = _api(admin)
    api.post(f"/api/v1/review/passes/{demo.pk}/claim")
    bad = api.post(
        f"/api/v1/review/passes/{demo.pk}/decide", {"decision": "changes"}, format="json"
    )
    assert bad.status_code == 400 and "demo call" in bad.json()["detail"]
    detail = api.get(f"/api/v1/review/passes/{demo.pk}").json()
    assert detail["stage_label"] == "Demo call" and detail["stage_kind"] == "check"
    assert (
        api.post(
            f"/api/v1/review/passes/{demo.pk}/decide", {"decision": "approve"}, format="json"
        ).status_code
        == 200
    )
    assert _do(people["second"], _open_pass(project, "second_pass")).status_code == 200
    project.refresh_from_db()
    assert project.state == ProjectState.APPROVED

    config = _api(people["first"]).get("/api/v1/review/config").json()
    assert config["stages"][1] == {
        "key": "demo_call",
        "label": "Demo call",
        "kind": "check",
        "admins_only": True,
    }


def test_custom_review_stage_sets_the_paid_hours(own, people):  # noqa: F811
    own.YSWS = parse_spec(
        _spec(
            reviews={
                "mode": "own",
                "stages": [
                    "first_pass",
                    "second_pass",
                    {"key": "final_look", "label": "Final look", "kind": "review"},
                ],
            },
            reviewer_pay={"enabled": False},
            multipliers={"quality": {"enabled": False}},
        )
    )
    reviewer = people["fraud"]
    project = _project(people["maker"], seconds=10 * HOUR)
    _ship(project)
    _do(people["first"], _open_pass(project, "first_pass"), approved_seconds=9 * HOUR)
    _do(people["second"], _open_pass(project, "second_pass"), approved_seconds=8 * HOUR)
    _do(reviewer, _open_pass(project, "final_look"), approved_seconds=5 * HOUR)
    assert LedgerEntry.objects.get(project=project, kind="ship").seconds == 5 * HOUR


def test_every_review_stage_needs_a_different_reviewer(own, people):  # noqa: F811
    final = {"key": "final_look", "label": "Final look", "kind": "review"}
    own.YSWS = parse_spec(
        _spec(reviews={"mode": "own", "stages": ["first_pass", "second_pass", final]})
    )
    project = _project(people["maker"])
    _ship(project)
    _do(people["first"], _open_pass(project, "first_pass"))
    _do(people["second"], _open_pass(project, "second_pass"))
    look = _open_pass(project, "final_look")
    for who in ("first", "second"):
        refused = _api(people[who]).post(f"/api/v1/review/passes/{look.pk}/claim")
        assert refused.status_code == 403 and "different reviewer" in refused.json()["detail"]
        queue = _api(people[who]).get("/api/v1/review/queue").json()
        assert look.pk not in [p["id"] for p in queue]
    assert _do(people["fraud"], look).status_code == 200


def test_checks_may_be_done_by_a_reviewer_of_the_same_round(own, people, make_user):  # noqa: F811
    check = {"key": "demo_call", "label": "Demo call", "kind": "check"}
    own.YSWS = parse_spec(
        _spec(reviews={"mode": "own", "stages": ["first_pass", check, "second_pass"]})
    )
    project = _project(people["maker"])
    _ship(project)
    _do(people["first"], _open_pass(project, "first_pass"))
    assert _do(people["first"], _open_pass(project, "demo_call")).status_code == 200


def test_spec_needs_a_reviewer_per_review_stage():
    final = {"key": "final_look", "label": "Final look", "kind": "review"}
    stages = ["fraud", "first_pass", "second_pass", final]
    with pytest.raises(SpecError) as short:
        parse_spec(
            _spec(reviews={"mode": "own", "stages": stages, "reviewers": ["U0ONE", "u2@x.org"]})
        )
    assert any("3 review stages need at least 3 reviewers" in e for e in short.value.errors)
    with pytest.raises(SpecError) as junk:
        parse_spec(
            _spec(
                reviews={"mode": "own", "stages": stages, "reviewers": ["U0ONE", "U0ONE", "nope"]}
            )
        )
    assert any("isn't a Slack ID" in e for e in junk.value.errors)
    ok = parse_spec(
        _spec(reviews={"mode": "own", "stages": stages, "reviewers": ["U0ONE", "U0TWO", "A@X.org"]})
    )
    assert ok.reviews.reviewers == ("U0ONE", "U0TWO", "a@x.org")
    # Older files without the list still load.
    assert parse_spec(_spec()).reviews.reviewers is None


def test_reviewers_cant_review_a_repo_they_shipped(own, people, make_user):  # noqa: F811
    alt = make_user(slack_id="U0ALT")
    repo = "https://github.com/first/pixel-weather"
    _project(people["first"], repo_url=repo, name="Mine")
    project = _project(alt, repo_url="http://GitHub.com/first/pixel-weather.git/")
    _ship(project)
    _do(people["fraud"], _open_pass(project, "fraud"))
    first = _open_pass(project, "first_pass")
    refused = _api(people["first"]).post(f"/api/v1/review/passes/{first.pk}/claim")
    assert refused.status_code == 403 and "your own project" in refused.json()["detail"]
    queue = _api(people["first"]).get("/api/v1/review/queue").json()
    assert first.pk not in [p["id"] for p in queue]


def test_decide_checks_ownership_again(own, people):  # noqa: F811
    project = _project(people["maker"])
    _ship(project)
    _do(people["fraud"], _open_pass(project, "fraud"))
    first = _open_pass(project, "first_pass")
    api = _api(people["first"])
    assert api.post(f"/api/v1/review/passes/{first.pk}/claim").status_code == 200
    # The reviewer ships the same repository from their own account meanwhile.
    _project(people["first"], repo_url=project.repo_url, name="Copy")
    decided = api.post(
        f"/api/v1/review/passes/{first.pk}/decide", {"decision": "approve"}, format="json"
    )
    assert decided.status_code == 403 and "your own project" in decided.json()["detail"]


def test_stage_spec_validation():
    with pytest.raises(SpecError) as caught:
        parse_spec(
            {
                "reviews": {
                    "mode": "own",
                    "stages": [
                        "first_pass",
                        "second_pass",
                        {"key": "Bad Key", "label": "x"},
                        {"key": "ok_key", "label": "", "kind": "nope"},
                        "first_pass",
                    ],
                }
            }
        )
    text = str(caught.value)
    for fragment in ("lower-case", "give the stage a name", "'check' or 'review'", "repeats"):
        assert fragment in text


# -- ship fields ------------------------------------------------------------------------------

FIELDS = [
    {
        "key": "country",
        "label": "Country",
        "type": "select",
        "options": ["IN", "US"],
        "required": True,
    },
    {"key": "video", "label": "Demo video", "type": "url"},
    {"key": "age_ok", "label": "I'm 18 or under", "type": "checkbox", "required": True},
    {"key": "team_size", "label": "Team size", "type": "number"},
]


def test_ship_fields_are_validated_required_and_shown(own, people):  # noqa: F811
    own.YSWS = parse_spec(_spec(ship_fields=FIELDS))
    maker = people["maker"]
    project = _project(maker)
    api = _api(maker)
    url = f"/api/v1/projects/{project.pk}/"

    session = _api().get("/api/v1/session").json()
    assert [f["key"] for f in session["rules"]["ship_fields"]] == [
        "country",
        "video",
        "age_ok",
        "team_size",
    ]

    bad = api.patch(
        url,
        {"extra": {"country": "FR", "video": "not a link", "age_ok": "yes", "nope": 1}},
        format="json",
    )
    assert bad.status_code == 400
    assert set(bad.json()["extra"]) == {"country", "video", "age_ok", "nope"}

    api.patch(url, {"extra": {"country": "IN"}}, format="json")
    blocked = api.post(f"{url}ship/")
    assert blocked.status_code == 409
    assert "extra.age_ok" in blocked.json()["fields"]

    ok = api.patch(
        url,
        {"extra": {"age_ok": True, "video": "https://v.example.test/x", "team_size": 2}},
        format="json",
    )
    assert ok.status_code == 200, ok.json()
    assert ok.json()["extra"] == {
        "country": "IN",
        "age_ok": True,
        "video": "https://v.example.test/x",
        "team_size": 2,
    }
    _ship(project)
    fraud = _open_pass(project, "fraud")
    detail = _api(people["fraud"]).get(f"/api/v1/review/passes/{fraud.pk}").json()
    assert {f["key"]: f["value"] for f in detail["project"]["fields"]}["country"] == "IN"


def test_ship_field_spec_validation():
    with pytest.raises(SpecError) as caught:
        parse_spec(
            {
                "ship_fields": [
                    {"key": "a1", "label": "x", "type": "select", "options": []},
                    {"key": "a1", "label": "y", "type": "colour"},
                ]
            }
        )
    text = str(caught.value)
    assert "1 to 30 choices" in text and "type: one of" in text and "share a key" in text


# -- payout blocks ------------------------------------------------------------------------------


def _paid(own, people, blocks, *, seconds=10 * HOUR, quality=None, **multipliers):  # noqa: F811
    own.YSWS = parse_spec(
        _spec(
            reviews={"mode": "own", "stages": ["first_pass", "second_pass"]},
            reviewer_pay={"enabled": False},
            multipliers={"quality": {"enabled": quality is not None}, **multipliers},
            payouts={"blocks": blocks},
        )
    )
    project = _project(people["maker"], seconds=seconds, name=f"P{LedgerEntry.objects.count()}")
    _ship(project)
    extra = {"quality": quality} if quality is not None else {}
    _do(people["first"], _open_pass(project, "first_pass"), **extra)
    _do(people["second"], _open_pass(project, "second_pass"), **extra)
    return LedgerEntry.objects.get(project=project, kind="ship")


def test_blocks_apply_in_order(own, people):  # noqa: F811
    # 10 h x 10 = 100. Bonus then quality: (100 + 20) x 1.5 = 180.
    entry = _paid(
        own,
        people,
        [{"type": "bonus", "amount": 20, "label": "Launch"}, {"type": "quality"}],
        quality=1.5,
    )
    assert entry.amount == 180
    assert entry.details["parts"] == [
        {"name": "Launch", "add": 20},
        {"name": "Quality score", "multiplier": 1.5},
    ]


def test_order_changes_the_result(own, people):  # noqa: F811
    # Quality then bonus: 100 x 1.5 + 20 = 170.
    entry = _paid(own, people, [{"type": "quality"}, {"type": "bonus", "amount": 20}], quality=1.5)
    assert entry.amount == 170


def test_cap_and_first_ship_only_bonus(own, people):  # noqa: F811
    blocks = [
        {"type": "bonus", "amount": 50, "when": "first_ship", "label": "Welcome"},
        {"type": "cap", "max": 120},
    ]
    first = _paid(own, people, blocks)
    assert first.amount == 120 and first.details["parts"][-1] == {"name": "Payout cap", "cap": 120}
    second = _paid(own, people, blocks, seconds=5 * HOUR)
    assert second.amount == 50 and second.details["parts"] == []


def test_block_spec_validation():
    with pytest.raises(SpecError) as caught:
        parse_spec(
            {
                "payouts": {
                    "blocks": [
                        {"type": "quality"},
                        {"type": "quality"},
                        {"type": "bonus", "amount": 0},
                        {"type": "cap"},
                        {"type": "teleport"},
                    ]
                }
            }
        )
    text = str(caught.value)
    assert "only appear once" in text and "amount: must be at least 1" in text
    assert "max: must be at least 1" in text and "type: one of" in text


def test_default_blocks_keep_old_behaviour():
    spec = parse_spec({})
    assert [b.type for b in spec.payout_blocks] == ["quality", "first_ship", "streak", "events"]
    assert not Review.objects.exists()
