"""The three-step ship page and Hackatime project links."""

from __future__ import annotations

from datetime import date
from unittest.mock import patch

import httpx
import pytest

from apps.hackatime import client as hackatime_client
from apps.hackatime.client import HackatimeError, HackatimeProject
from apps.hackatime.models import HackatimeAccount
from apps.projects.checks import CheckResult, CheckStatus
from apps.projects.models import HackatimeLink, Project
from apps.projects.services import (
    CheckOutcome,
    CheckSource,
    HackatimeLinkError,
    set_hackatime_projects,
)
from apps.reviews.ari import AriShip
from apps.reviews.models import Review
from apps.reviews.services import build_payload, submission_problems

pytestmark = pytest.mark.django_db

PASSED = CheckOutcome(result=CheckResult(CheckStatus.PASSED, [], {}), source=CheckSource.GITHUB)
HACKATIME = [
    HackatimeProject(name="engine", total_seconds=7200),
    HackatimeProject(name="engine-docs", total_seconds=1800),
    HackatimeProject(name="old-game", total_seconds=600),
]


def _project(user, name="Analytical engine", **fields):
    values = {
        "repo_url": "https://github.com/example/engine",
        "demo_url": "https://engine.example",
        "description": "A mechanical computer",
    }
    values.update(fields)
    return Project.objects.create(user=user, name=name, **values)


def _link(project, *names):
    for name in names:
        HackatimeLink.objects.create(project=project, user=project.user, name=name)


def _fake_check(project, *, status="pass", seconds=9000, reasons=()):
    """Stand-in for run_project_check: store a verdict like the real one does."""
    project.check_status = status
    project.check_reasons = list(reasons)
    project.total_seconds = seconds
    project.save()
    return PASSED


@pytest.fixture
def shipper(client, make_user):
    user = make_user(slack_id="U123")
    client.force_login(user)
    return user


@pytest.fixture
def hackatime():
    with patch("apps.web.views.hackatime_services.list_projects", return_value=HACKATIME) as m:
        yield m


def _url(project, step=""):
    return f"/projects/{project.pk}/ship/" + (f"?step={step}" if step else "")


# -- links -------------------------------------------------------------------


def test_a_project_can_link_several_hackatime_projects(make_user):
    project = _project(make_user())
    set_hackatime_projects(project, ["engine", "engine-docs", "engine"])
    assert list(project.hackatime_links.values_list("name", flat=True)) == [
        "engine",
        "engine-docs",
    ]
    set_hackatime_projects(project, ["engine"])
    assert list(project.hackatime_links.values_list("name", flat=True)) == ["engine"]


def test_a_hackatime_project_belongs_to_one_program_project(make_user):
    user = make_user()
    first, second = _project(user, "First"), _project(user, "Second")
    set_hackatime_projects(first, ["engine"])
    with pytest.raises(HackatimeLinkError, match="already linked"):
        set_hackatime_projects(second, ["engine", "other"])
    assert not second.hackatime_links.exists()

    # Another person's project of the same name is a different Hackatime project.
    set_hackatime_projects(_project(make_user()), ["engine"])


def test_at_least_one_hackatime_project_is_required(make_user):
    with pytest.raises(HackatimeLinkError, match="at least one"):
        set_hackatime_projects(_project(make_user()), [])


def test_submission_needs_hackatime_projects_and_time(make_user):
    project = _project(make_user(slack_id="U1"), total_seconds=None)
    assert "hackatime" in submission_problems(project)
    _link(project, "engine", "engine-docs")
    assert "hackatime_time" in submission_problems(project)
    project.total_seconds = 60
    assert submission_problems(project) == []
    assert build_payload(project)["hackatime_projects"] == ["engine", "engine-docs"]


# -- Hackatime client: the start-date filter ----------------------------------


def test_project_list_and_stats_are_filtered_by_the_start_date(settings, respx_mock):
    settings.HACKATIME_API_BASE = "https://hackatime.test"
    listing = respx_mock.get("https://hackatime.test/api/v1/authenticated/projects").mock(
        return_value=httpx.Response(
            200,
            json={
                "projects": [
                    {"name": "small", "total_seconds": 60},
                    {"name": "big", "total_seconds": 7200},
                    {"name": "", "total_seconds": 5},
                ]
            },
        )
    )
    stats = respx_mock.get("https://hackatime.test/api/v1/users/42/stats").mock(
        return_value=httpx.Response(200, json={"data": {"total_seconds": 99, "languages": []}})
    )

    projects = hackatime_client.list_projects("tok", since=date(2026, 12, 1))
    assert [p.name for p in projects] == ["big", "small"]
    assert listing.calls[-1].request.url.params["start_date"] == "2026-12-01"

    result = hackatime_client.fetch_stats(
        "tok", "42", projects=["big", "small"], since=date(2026, 12, 1)
    )
    sent = stats.calls[-1].request.url.params
    assert sent["start_date"] == "2026-12-01"
    assert sent["filter_by_project"] == "big,small"
    assert result.total_seconds == 99


def test_the_project_check_uses_only_linked_projects_since_the_start_date(settings, make_user):
    from cryptography.fernet import Fernet

    from apps.projects import services

    settings.FIELD_ENCRYPTION_KEYS = [Fernet.generate_key().decode()]
    settings.HACKATIME_START_DATE = date(2026, 12, 1)
    user = make_user()
    HackatimeAccount.objects.create(user=user, hackatime_user_id="42", access_token="tok")
    project = _project(user, repo_url="")
    _link(project, "engine", "engine-docs")
    stats = hackatime_client.HackatimeStats(languages={"Java": 100.0}, total_seconds=3600)
    with patch("apps.projects.services.fetch_stats", return_value=stats) as fetch:
        services.run_project_check(project)
    kwargs = fetch.call_args.kwargs
    assert kwargs["projects"] == ["engine", "engine-docs"]
    assert kwargs["since"] == date(2026, 12, 1)
    project.refresh_from_db()
    assert project.total_seconds == 3600


def test_hackatime_start_date_is_read_from_the_environment():
    from config.env import Env

    env = Env({"HACKATIME_START_DATE": "2026-12-01", "BAD": "December"})
    assert env.date("HACKATIME_START_DATE") == date(2026, 12, 1)
    assert env.date("BAD") is None and env.errors


# -- step 1: details ----------------------------------------------------------


def test_details_lists_hackatime_projects_with_a_search_box(client, shipper, hackatime, settings):
    settings.HACKATIME_START_DATE = date(2026, 12, 1)
    _link(_project(shipper, "Other"), "old-game")
    project = _project(shipper)

    page = client.get(_url(project)).content.decode()

    assert 'id="ht-search"' in page
    assert "engine-docs" in page and "2.0 h" in page
    assert "since 1 Dec 2026" in page
    # Linked elsewhere: shown, but it can't be picked.
    assert 'value="old-game" disabled' in page and "linked to Other" in page


def test_details_saves_links_and_moves_on_to_the_checks(client, shipper, hackatime):
    project = _project(shipper)
    response = client.post(
        _url(project),
        {
            "step": "details",
            "repo_url": "https://github.com/example/engine",
            "demo_url": "https://engine.example",
            "hackatime_projects": ["engine", "engine-docs"],
        },
    )
    assert response.status_code == 302
    assert response["Location"] == _url(project, "checks")
    assert sorted(project.hackatime_links.values_list("name", flat=True)) == [
        "engine",
        "engine-docs",
    ]


def test_details_refuses_no_hackatime_project_or_a_taken_one(client, shipper, hackatime):
    _link(_project(shipper, "Other"), "old-game")
    project = _project(shipper)
    base = {"step": "details", "repo_url": project.repo_url, "demo_url": project.demo_url}

    none = client.post(_url(project), base)
    assert none.status_code == 200
    assert b"Pick at least one Hackatime project." in none.content

    taken = client.post(_url(project), {**base, "hackatime_projects": ["old-game"]})
    assert taken.status_code == 200
    assert not project.hackatime_links.exists()


def test_details_explains_when_hackatime_is_not_connected(client, shipper):
    project = _project(shipper)
    page = client.get(_url(project)).content
    assert b"Connect Hackatime" in page


def test_details_survives_hackatime_being_down(client, shipper):
    project = _project(shipper)
    _link(project, "engine")
    with patch(
        "apps.web.views.hackatime_services.list_projects",
        side_effect=HackatimeError("unavailable", "down"),
    ):
        page = client.get(_url(project)).content
    assert b"can't be reached" in page
    assert b'value="engine" checked' in page


# -- step 2: checks -------------------------------------------------------------


def test_checks_need_hackatime_projects_first(client, shipper):
    project = _project(shipper)
    response = client.get(_url(project, "checks"))
    assert response.status_code == 302 and response["Location"] == _url(project)


def test_checks_show_results_and_need_every_confirmation(client, shipper):
    project = _project(shipper)
    _link(project, "engine")
    with patch("apps.web.views.run_project_check", side_effect=_fake_check):
        page = client.get(_url(project, "checks")).content.decode()
    assert "Project rules check" in page and "2.5 h" in page
    assert 'name="ack_readme"' in page

    partial = client.post(_url(project), {"step": "checks", "ack_link": "on"})
    assert partial.status_code == 200
    assert b"Confirm every item" in partial.content

    acks = {f"ack_{k}": "on" for k in ("link", "shot", "desc", "ai", "readme")}
    done = client.post(_url(project), {"step": "checks", **acks})
    assert done.status_code == 302 and done["Location"] == _url(project, "review")


def test_a_failed_check_blocks_the_review_step(client, shipper):
    project = _project(shipper)
    _link(project, "engine")
    with patch(
        "apps.web.views.run_project_check",
        side_effect=lambda p: _fake_check(p, status="fail", reasons=["too much kotlin"]),
    ):
        page = client.get(_url(project, "checks")).content
    assert b"too much kotlin" in page

    acks = {f"ack_{k}": "on" for k in ("link", "shot", "desc", "ai", "readme")}
    response = client.post(_url(project), {"step": "checks", **acks})
    assert response.status_code == 200
    assert b"Fix the failed checks" in response.content


# -- step 3: review and submit -----------------------------------------------------


def _through_checks(client, project):
    _fake_check(project)
    acks = {f"ack_{k}": "on" for k in ("link", "shot", "desc", "ai", "readme")}
    assert client.post(_url(project), {"step": "checks", **acks}).status_code == 302


def test_review_needs_the_checks_first(client, shipper):
    project = _project(shipper)
    _link(project, "engine")
    response = client.get(_url(project, "review"))
    assert response.status_code == 302 and response["Location"] == _url(project, "checks")


def test_review_shows_everything_then_submits(client, shipper, hackatime):
    project = _project(shipper)
    _link(project, "engine", "engine-docs")
    _through_checks(client, project)

    page = client.get(_url(project, "review")).content.decode()
    for text in (
        "Analytical engine",
        "A mechanical computer",
        "https://github.com/example/engine",
        "https://engine.example",
        "engine (2.0 h)",
        "engine-docs (0.5 h)",
        "2.5 h",
        "U123",
        "Submit for review",
    ):
        assert text in page, text

    with (
        patch("apps.reviews.services.run_project_check", return_value=PASSED),
        patch(
            "apps.reviews.services.ari.submit_ship",
            return_value=AriShip(id="ari-1", status="accepted"),
        ) as submit_ship,
    ):
        response = client.post(_url(project), {"step": "submit"})

    assert response.status_code == 302 and response["Location"] == "/home"
    sent = submit_ship.call_args.args[0]
    assert sent["hackatime_projects"] == ["engine", "engine-docs"]
    project.refresh_from_db()
    assert project.state == "in_review"
    assert Review.objects.filter(project=project).exists()


def test_changing_the_project_after_the_checks_sends_you_back(client, shipper):
    project = _project(shipper)
    _link(project, "engine")
    _through_checks(client, project)
    Project.objects.filter(pk=project.pk).update(demo_url="https://changed.example")

    with patch("apps.reviews.services.ari.submit_ship") as submit_ship:
        response = client.post(_url(project), {"step": "submit"})
    assert response["Location"] == _url(project, "checks")
    submit_ship.assert_not_called()


def test_a_shipped_project_shows_a_read_only_summary(client, shipper):
    project = _project(shipper)
    _link(project, "engine")
    project.mark_submitted()
    project.save()

    page = client.get(_url(project)).content
    assert b"can't change" in page
    assert b"Submit for review" not in page
    response = client.post(_url(project), {"step": "details", "hackatime_projects": ["x"]})
    assert response.status_code == 200
    assert list(project.hackatime_links.values_list("name", flat=True)) == ["engine"]
