"""Endpoints the React app needs: session bootstrap, Hackatime picker, linking, shell."""

from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from apps.hackatime.client import HackatimeError, HackatimeProject
from apps.ledger.models import LedgerEntry
from apps.projects.models import Project


def _api(user=None) -> APIClient:
    client = APIClient()
    if user is not None:
        client.force_authenticate(user)
    return client


@pytest.fixture
def hackatime(monkeypatch):
    """The user's Hackatime projects, without calling Hackatime."""
    state = {"projects": [HackatimeProject("game", 7200), HackatimeProject("site", 3600)]}

    def fake(*, user):
        if isinstance(state["projects"], Exception):
            raise state["projects"]
        return state["projects"]

    monkeypatch.setattr("apps.hackatime.services.list_projects", fake)
    return state


@pytest.mark.django_db
def test_session_for_a_visitor_has_program_rules_and_a_csrf_token(client):
    data = client.get("/api/v1/session").json()
    assert data["user"] is None
    assert data["program"]["name"] == "YSWS" and data["program"]["currency_symbol"] == "TK"
    assert data["rules"]["currency_per_hour"] == 5
    assert data["csrf_token"]
    assert "csrftoken" in client.cookies


def test_session_for_a_user_has_balance_and_hackatime_state(client, make_user):
    user = make_user(display_name="Ada")
    LedgerEntry.objects.create(
        user=user, kind="adjustment", amount=12, reason="t", idempotency_key="s:1"
    )
    client.force_login(user)
    me = client.get("/api/v1/session").json()["user"]
    assert me["display_name"] == "Ada" and me["balance"] == 12
    assert me["hackatime_connected"] is False and me["is_admin"] is False


def test_banned_users_are_signed_out(client, make_user):
    client.force_login(make_user(is_banned=True))
    assert client.get("/api/v1/session").status_code == 403  # the ban middleware
    assert client.get("/api/v1/session").json()["user"] is None


def test_hackatime_projects_are_listed_longest_first(make_user, hackatime):
    response = _api(make_user()).get("/api/v1/hackatime/projects")
    assert response.status_code == 200
    assert [p["name"] for p in response.json()] == ["game", "site"]


def test_hackatime_projects_need_a_connection(make_user, hackatime):
    from apps.hackatime.services import NotLinked

    hackatime["projects"] = NotLinked("no")
    assert _api(make_user()).get("/api/v1/hackatime/projects").status_code == 409
    hackatime["projects"] = HackatimeError("down", "down")
    assert _api(make_user()).get("/api/v1/hackatime/projects").status_code == 503


@pytest.mark.django_db
def test_hackatime_projects_need_sign_in():
    assert _api().get("/api/v1/hackatime/projects").status_code == 403


def test_owner_links_their_hackatime_projects(make_user, hackatime):
    user = make_user()
    project = Project.objects.create(user=user, name="Game")
    url = f"/api/v1/projects/{project.pk}/hackatime/"

    response = _api(user).put(url, {"names": ["game", "site"]}, format="json")

    assert response.status_code == 200
    assert response.json()["hackatime_projects"] == ["game", "site"]


def test_unknown_or_foreign_names_are_refused(make_user, hackatime):
    user = make_user()
    project = Project.objects.create(user=user, name="Game")
    url = f"/api/v1/projects/{project.pk}/hackatime/"

    assert _api(user).put(url, {"names": ["not-mine"]}, format="json").status_code == 400
    assert _api(user).put(url, {"names": "game"}, format="json").status_code == 400
    assert _api(make_user()).put(url, {"names": ["game"]}, format="json").status_code == 403
    assert not project.hackatime_links.exists()


def test_a_shipped_project_cannot_relink(make_user, hackatime):
    user = make_user()
    project = Project.objects.create(user=user, name="Game")
    project.mark_submitted()
    project.save()
    url = f"/api/v1/projects/{project.pk}/hackatime/"
    assert _api(user).put(url, {"names": ["game"]}, format="json").status_code == 409


def test_spa_shell_is_served_for_every_app_route(client, tmp_path, monkeypatch):
    index = tmp_path / "index.html"
    index.write_text("<div id=root></div>")
    monkeypatch.setattr("apps.web.api.SPA_INDEX", index)
    for url in ("/app", "/app/", "/app/projects/3", "/app/shop"):
        response = client.get(url)
        assert response.status_code == 200 and b"id=root" in response.content, url


def test_spa_shell_explains_a_missing_build(client, tmp_path, monkeypatch):
    monkeypatch.setattr("apps.web.api.SPA_INDEX", tmp_path / "missing.html")
    monkeypatch.setattr("apps.web.api.SITE_INDEX", tmp_path / "missing-site.html")
    response = client.get("/app/")
    assert response.status_code == 503 and b"npm run build" in response.content


def test_starter_site_is_served_when_there_is_no_react_build(client, tmp_path, monkeypatch):
    site = tmp_path / "index.html"
    site.write_text("<!doctype html><title>Starter</title>")
    monkeypatch.setattr("apps.web.api.SPA_INDEX", tmp_path / "missing.html")
    monkeypatch.setattr("apps.web.api.SITE_INDEX", site)
    response = client.get("/app/projects/1")
    assert response.status_code == 200 and b"Starter" in response.content


def test_session_hands_over_flash_messages_once(client, make_user, monkeypatch):
    def refuse(*, request):
        raise HackatimeError("not_configured", "Hackatime isn't set up here.")

    monkeypatch.setattr("apps.hackatime.services.start_connection", refuse)
    client.force_login(make_user())
    # A failed connect started from the app redirects back with a flash message.
    response = client.get("/api/v1/hackatime/connect", {"next": "/app/settings"})
    assert response.status_code == 302 and response["Location"] == "/app/settings"

    first = client.get("/api/v1/session").json()["messages"]
    assert first == [{"level": "error", "text": "Hackatime isn't set up here."}]
    assert client.get("/api/v1/session").json()["messages"] == []


def test_admins_can_ask_for_only_their_own_ledger_rows(make_user):
    admin = make_user(role="admin")
    other = make_user()
    LedgerEntry.objects.create(
        user=admin, kind="adjustment", amount=5, reason="a", idempotency_key="m:1"
    )
    LedgerEntry.objects.create(
        user=other, kind="adjustment", amount=7, reason="o", idempotency_key="m:2"
    )

    everyone = _api(admin).get("/api/v1/ledger/").json()["results"]
    mine = _api(admin).get("/api/v1/ledger/", {"mine": "1"}).json()["results"]

    assert sorted(row["amount"] for row in everyone) == [5, 7]
    assert [row["amount"] for row in mine] == [5]
