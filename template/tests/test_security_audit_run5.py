"""Regression tests for the fifth security audit's fixes (run 2 of the audit skill)."""

from __future__ import annotations

import os
import subprocess

import pytest
from rest_framework.test import APIClient

from tests.test_oauth import oidc  # noqa: F401  (fixture)
from tests.test_own_reviews import own, people  # noqa: F401  (fixtures)

# -- program: .env export must be inert when sourced ----------------------------------


@pytest.mark.django_db
def test_env_export_runs_nothing_when_sourced(make_user, tmp_path):
    admin = make_user(role="admin")
    api = APIClient()
    api.force_authenticate(admin)
    marker = tmp_path / "ran"
    values = {
        "name": f"n;touch${{IFS}}{marker}",
        "tagline": f"t `touch {marker}` $(touch {marker}) ${{HOME}}",
        "site_url": f"https://y.dev/$(touch${{IFS}}{marker})",
    }
    assert api.patch("/api/v1/setup", {"values": values}, format="json").status_code == 200
    export = api.get("/api/v1/setup/env").content.decode()
    env_file = tmp_path / "x.env"
    env_file.write_text(export)

    script = 'set -a && . "$1" && set +a && printf "%s\\n%s" "$PROGRAM_NAME" "$PROGRAM_TAGLINE"'
    result = subprocess.run(  # noqa: S603 - the test runs sh on purpose
        ["sh", "-c", script, "sh", str(env_file)],  # noqa: S607
        capture_output=True,
        text=True,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": "/nowhere"},
        check=True,
    )
    assert not marker.exists()
    name, tagline = result.stdout.split("\n")
    assert name == values["name"]
    assert tagline == values["tagline"]


def test_env_line_leaves_single_quotes_for_the_operator():
    from apps.program.services import _env_line

    assert _env_line("X", "it's") == "# X=  (contains a single quote; set it by hand)"
    assert _env_line("X", "a b") == "X='a b'"


# -- accounts: impersonation can't be used to review ----------------------------------


@pytest.mark.django_db
def test_admins_cannot_impersonate_reviewers(make_user):
    admin = make_user(role="admin")
    reviewer = make_user(is_reviewer=True)
    api = APIClient()
    api.force_login(admin)
    response = api.post(f"/api/v1/users/{reviewer.pk}/impersonate")
    assert response.status_code == 403


@pytest.mark.django_db
def test_impersonated_session_cannot_review(own, make_user):  # noqa: F811
    from apps.accounts.roles import set_reviewer

    admin = make_user(role="admin")
    target = make_user()
    api = APIClient()
    api.force_login(admin)
    assert api.post(f"/api/v1/users/{target.pk}/impersonate").status_code == 200
    # Flagged a reviewer after the impersonation began: still no review access.
    set_reviewer(actor=admin, target=target, is_reviewer=True)
    assert api.get("/api/v1/review/queue").status_code == 403
    assert api.get("/review").status_code == 403


# -- accounts: only a superuser edits a superuser -------------------------------------


@pytest.mark.django_db
def test_admin_cannot_rename_a_superuser(make_user):
    admin = make_user(role="admin")
    boss = make_user(role="admin", display_name="Boss", is_superuser=True)
    api = APIClient()
    api.force_authenticate(admin)
    response = api.patch(f"/api/v1/users/{boss.pk}", {"display_name": "Renamed"}, format="json")
    assert response.status_code == 403
    boss.refresh_from_db()
    assert boss.display_name == "Boss"


@pytest.mark.django_db
def test_superuser_can_still_rename_a_superuser(make_user):
    root = make_user(role="admin", is_superuser=True)
    boss = make_user(role="admin", display_name="Boss", is_superuser=True)
    api = APIClient()
    api.force_authenticate(root)
    response = api.patch(f"/api/v1/users/{boss.pk}", {"display_name": "Chief"}, format="json")
    assert response.status_code == 200


# -- ledger: re-shipping a rejected project doesn't restore the streak ----------------


def test_reshipping_a_rejected_project_keeps_the_streak_broken(own, people):  # noqa: F811
    from apps.ledger.models import LedgerEntry
    from config.spec import parse_spec
    from tests.test_own_reviews import (
        HOUR,
        _approve_through,
        _do,
        _open_pass,
        _project,
        _ship,
        _spec,
    )

    own.YSWS = parse_spec(
        _spec(
            reviewer_pay={"enabled": False},
            multipliers={
                "quality": {"enabled": False},
                "first_ship": {"enabled": False},
                "streak": {"enabled": True, "step": 0.25, "max": 1.5},
            },
        )
    )
    maker = people["maker"]
    for name in ("A", "B"):
        project = _project(maker, seconds=HOUR, name=name)
        _ship(project)
        _approve_through(project, people)
    rejected = _project(maker, seconds=HOUR, name="C")
    _ship(rejected)
    assert _do(people["fraud"], _open_pass(rejected, "fraud"), decision="reject").status_code == 200
    later = _project(maker, seconds=HOUR, name="D")
    _ship(later)
    rejected.refresh_from_db()
    _ship(rejected)
    _approve_through(later, people)
    entry = LedgerEntry.objects.get(project=later, kind="ship")
    assert entry.amount == 10, entry.details


# -- accounts: an unverified email claim can't make someone a listed reviewer ---------


@pytest.mark.django_db
def test_unverified_email_claim_does_not_grant_reviewer(client, oidc, settings):  # noqa: F811
    from apps.accounts.models import User
    from config.spec import parse_spec
    from tests.test_oauth import _finish

    settings.YSWS = parse_spec(
        {
            "reviews": {
                "mode": "own",
                "stages": ["first_pass", "second_pass"],
                "reviewers": ["reviewer@example.com", "U0OTHER1"],
            }
        }
    )
    _finish(client, oidc, sub="hca_x", email="Reviewer@Example.com", email_verified=False)
    user = User.objects.get(hca_id="hca_x")
    assert not user.is_reviewer
    assert user.email in (None, "")


# -- projects: private repositories read with the operator token stay hidden ----------


@pytest.mark.django_db
def test_project_check_refuses_private_repositories(make_user, settings, respx_mock):
    import httpx

    from apps.projects.models import Project
    from apps.projects.services import _from_github

    settings.GITHUB_TOKEN = "operator-token"
    base = "https://api.github.com/repos/someorg/secret"
    respx_mock.get(base).mock(return_value=httpx.Response(200, json={"private": True}))
    languages = respx_mock.get(f"{base}/languages").mock(
        return_value=httpx.Response(200, json={"Python": 10_000})
    )
    project = Project.objects.create(
        user=make_user(), name="p", repo_url="https://github.com/someorg/secret"
    )
    with __import__("unittest.mock").mock.patch(
        "apps.integrations.github._assert_public_host", lambda host: None
    ):
        assert _from_github(project) == ({}, [], "not_found")
    assert not languages.called


# -- web: the ship wizard spends the hackatime_sync budget ----------------------------


@pytest.mark.django_db
def test_ship_wizard_hackatime_lookups_are_rate_limited(client, make_user, settings):
    from unittest.mock import patch

    from apps.hackatime import services as hackatime_services
    from apps.projects.models import Project

    settings.RATE_LIMITS = {**settings.RATE_LIMITS, "hackatime_sync": (2, 3600)}
    user = make_user()
    project = Project.objects.create(user=user, name="p")
    client.force_login(user)
    with patch.object(hackatime_services, "list_projects", return_value=[]) as upstream:
        for _ in range(4):
            assert client.get(f"/projects/{project.pk}/ship/").status_code == 200
    assert upstream.call_count == 2


# -- spec: oversized reviewer lists are refused before any per-entry work -------------


def test_huge_reviewer_lists_are_refused_quickly():
    import time

    from config.spec import _parse_reviewers

    errors: list[str] = []
    start = time.perf_counter()
    _parse_reviewers(errors, [f"U{i:06d}A" for i in range(36_000)])
    assert time.perf_counter() - start < 0.5
    assert errors == ["reviews.reviewers: at most 500"]


# -- reviewing: non-finite quality is a 400, not a 500 --------------------------------


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-inf"])
def test_non_finite_quality_is_rejected(value, settings):
    from types import SimpleNamespace

    from apps.reviewing.services import PipelineError, _clean_decision
    from config.spec import parse_spec

    settings.YSWS = parse_spec({"multipliers": {"quality": {"enabled": True}}})
    review_pass = SimpleNamespace(kind="review", project=SimpleNamespace(total_seconds=3600))
    with pytest.raises(PipelineError) as exc:
        _clean_decision(
            review_pass, {"decision": "approve", "approved_seconds": 60, "quality": value}
        )
    assert exc.value.status == 400
