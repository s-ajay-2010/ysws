"""The builder: blueprint checks, generated files, downloads and the GitHub flow."""

from __future__ import annotations

import io
import json
import zipfile

import httpx
import pytest

from forge import github
from forge.blueprint import to_ysws
from forge.render import render

pytestmark = pytest.mark.django_db

API = "https://api.github.test"
WEB = "https://github.test"


def _bp(**overrides) -> dict:
    bp = {
        "program": {"name": "Pixel Forge", "tagline": "Make a pixel thing"},
        "currency": {"name": "Pixels", "symbol": "PX", "per_hour": 8, "max_hours": 40},
        "reviews": {
            "mode": "own",
            "stages": ["first_pass", "fraud", "second_pass"],
            "reviewers": ["U0REVIEW1", "reviewer@example.com"],
        },
        "reviewer_pay": {"enabled": True, "per_review": 3},
        "multipliers": {
            "quality": {"enabled": True, "min": 0.5, "max": 2, "default": 1},
            "first_ship": {"enabled": True, "multiplier": 1.5},
            "streak": {"enabled": True, "step": 0.1, "max": 1.5},
            "events": True,
        },
        "events": [
            {
                "name": "Launch week",
                "starts_at": "2027-01-04T00:00:00Z",
                "ends_at": "2027-01-11T00:00:00Z",
                "ship_multiplier": 2,
                "reviewer_multiplier": 1.5,
            }
        ],
        "modules": {"shop": True, "slack": False, "airtable": False},
    }
    bp.update(overrides)
    return bp


def _post(client, url, body):
    token = client.get("/api/config").json()["csrf_token"]
    return client.post(
        url, data=json.dumps(body), content_type="application/json", HTTP_X_CSRFTOKEN=token
    )


# -- blueprint --------------------------------------------------------------------------


def test_a_good_blueprint_becomes_ysws_json():
    ysws, errors = to_ysws(_bp())
    assert errors == []
    assert ysws["env"]["PROGRAM_NAME"] == "Pixel Forge"
    assert ysws["env"]["PROGRAM_SLUG"] == "pixel-forge"
    assert ysws["env"]["CURRENCY_PER_HOUR"] == 8
    assert ysws["env"]["MAX_HOURS_PER_PROJECT"] == 40
    assert ysws["reviews"]["stages"] == ["first_pass", "fraud", "second_pass"]
    assert ysws["events"][0]["ship_multiplier"] == 2


def test_bad_blueprints_list_every_problem():
    _, errors = to_ysws(
        _bp(
            program={"name": "", "slug": "Bad Slug"},
            reviews={"mode": "own", "stages": ["fraud", "first_pass"]},
            multipliers={"quality": {"enabled": True, "min": 3, "max": 1}},
        )
    )
    assert any(e.startswith("program.name") for e in errors)
    # Structural errors stop before the template's checks run.
    _, errors = to_ysws(
        _bp(
            reviews={"mode": "own", "stages": ["fraud", "first_pass"]},
            multipliers={"quality": {"enabled": True, "min": 3, "max": 1}},
            rules={"lang_min_ratio": 0.5},
        )
    )
    text = " ".join(errors)
    assert "first_pass and second_pass" in text
    assert "min can't be above" in text
    assert "LANG_MIN_RATIO" in text


def test_validate_endpoint_returns_the_preview(client):
    data = _post(client, "/api/validate", {"blueprint": _bp()}).json()
    assert data["ok"] is True
    paths = [e["path"] for e in data["endpoints"]]
    assert "/api/v1/review/queue" in paths and "/review" in paths
    assert "/api/v1/slack/events" not in paths
    assert data["slug"] == "pixel-forge"


def test_writes_need_the_csrf_token(client):
    response = client.post("/api/validate", data="{}", content_type="application/json")
    assert response.status_code == 403


# -- generated files ------------------------------------------------------------------------


def test_render_produces_a_complete_backend():
    ysws, _ = to_ysws(_bp())
    files = render(_bp(), ysws)
    for path in (
        "manage.py",
        "config/spec.py",
        "apps/reviewing/services.py",
        "apps/ledger/payouts.py",
        "ysws.json",
        ".gitignore",
        ".env.example",
        ".github/workflows/ci.yml",
        "docs/BACKEND.md",
        "README.md",
    ):
        assert path in files, path
    assert not any("__pycache__" in p or p.endswith(".pyc") for p in files)
    assert not any(p in files for p in (".env", "db.sqlite3"))
    readme = files["README.md"].decode()
    assert "# Pixel Forge backend" in readme
    assert "First pass → Fraud check → Second pass" in readme
    assert "3 PX per review" in readme
    assert json.loads(files["ysws.json"]) == ysws


def test_download_is_a_zip_of_the_backend(client):
    response = _post(client, "/api/download", {"blueprint": _bp()})
    assert response.status_code == 200
    assert response["Content-Type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(response.content)).namelist()
    assert "pixel-forge-backend/ysws.json" in names
    assert "pixel-forge-backend/manage.py" in names


def test_download_refuses_a_bad_blueprint(client):
    response = _post(client, "/api/download", {"blueprint": _bp(program={"name": ""})})
    assert response.status_code == 400
    assert response.json()["errors"]


# -- GitHub ---------------------------------------------------------------------------------


@pytest.fixture
def gh(settings):
    settings.GITHUB_CLIENT_ID = "cid"
    settings.GITHUB_CLIENT_SECRET = "csecret"  # noqa: S105
    settings.GITHUB_API = API
    settings.GITHUB_WEB = WEB
    settings.BUILDER_APP_URL = "/"
    return settings


def _me(scopes="repo, workflow, read:org"):
    return httpx.Response(200, json={"login": "me"}, headers={"X-OAuth-Scopes": scopes})


def _connect(client, respx_mock):
    start = client.get("/api/github/login")
    assert start.status_code == 302 and start["Location"].startswith(f"{WEB}/login/oauth/authorize")
    state = client.session[github.SESSION_STATE]
    respx_mock.post(f"{WEB}/login/oauth/access_token").mock(
        return_value=httpx.Response(200, json={"access_token": "gho_secret"})
    )
    done = client.get(f"/api/github/callback?code=abc&state={state}")
    assert done.status_code == 302 and done["Location"] == "/?github=connected"


def test_github_connect_keeps_the_token_server_side(client, gh, respx_mock):
    _connect(client, respx_mock)
    raw = client.session[github.SESSION_TOKEN]
    assert "gho_secret" not in raw
    respx_mock.get(f"{API}/user").mock(
        return_value=httpx.Response(200, json={"login": "orgperson", "avatar_url": "a"})
    )
    respx_mock.get(f"{API}/user/orgs").mock(
        return_value=httpx.Response(200, json=[{"login": "hackclub-ysws"}])
    )
    me = client.get("/api/github/me").json()
    assert me == {
        "connected": True,
        "login": "orgperson",
        "avatar_url": "a",
        "owners": ["orgperson", "hackclub-ysws"],
    }
    assert "gho_secret" not in json.dumps(me)


def test_callback_refuses_a_forged_state(client, gh):
    client.get("/api/github/login")
    assert client.get("/api/github/callback?code=abc&state=forged").status_code == 400


def test_create_makes_the_repo_and_pushes_one_commit(client, gh, respx_mock):
    _connect(client, respx_mock)
    respx_mock.get(f"{API}/user").mock(return_value=_me())
    create = respx_mock.post(f"{API}/orgs/hackclub-ysws/repos").mock(
        return_value=httpx.Response(
            201,
            json={
                "full_name": "hackclub-ysws/pixel-forge-backend",
                "default_branch": "main",
                "html_url": "https://github.test/hackclub-ysws/pixel-forge-backend",
            },
        )
    )
    repo = f"{API}/repos/hackclub-ysws/pixel-forge-backend"
    respx_mock.get(f"{repo}/git/ref/heads/main").mock(
        return_value=httpx.Response(200, json={"object": {"sha": "base"}})
    )
    blobs = respx_mock.post(f"{repo}/git/blobs").mock(
        return_value=httpx.Response(201, json={"sha": "blob"})
    )
    tree = respx_mock.post(f"{repo}/git/trees").mock(
        return_value=httpx.Response(201, json={"sha": "tree"})
    )
    commit = respx_mock.post(f"{repo}/git/commits").mock(
        return_value=httpx.Response(201, json={"sha": "commit"})
    )
    ref = respx_mock.patch(f"{repo}/git/refs/heads/main").mock(
        return_value=httpx.Response(200, json={})
    )

    response = _post(
        client,
        "/api/github/create",
        {
            "blueprint": _bp(),
            "repo": {"owner": "hackclub-ysws", "name": "pixel-forge-backend", "private": True},
        },
    )
    assert response.status_code == 201, response.json()
    assert response.json()["url"] == "https://github.test/hackclub-ysws/pixel-forge-backend"

    assert json.loads(create.calls[0].request.content)["private"] is True
    sent_tree = json.loads(tree.calls[0].request.content)["tree"]
    paths = {entry["path"] for entry in sent_tree}
    assert {"ysws.json", "manage.py", "apps/reviewing/views.py"} <= paths
    assert blobs.called  # the font is binary
    assert json.loads(commit.calls[0].request.content)["parents"] == ["base"]
    assert json.loads(ref.calls[0].request.content)["sha"] == "commit"
    for call in respx_mock.calls:
        if call.request.url.host == "api.github.test":
            assert call.request.headers["authorization"] == "Bearer gho_secret"


def test_create_reports_github_errors(client, gh, respx_mock):
    _connect(client, respx_mock)
    respx_mock.get(f"{API}/user").mock(return_value=_me())
    respx_mock.post(f"{API}/user/repos").mock(
        return_value=httpx.Response(
            422,
            json={
                "message": "Validation Failed",
                "errors": [{"message": "name already exists on this account"}],
            },
        )
    )
    response = _post(
        client, "/api/github/create", {"blueprint": _bp(), "repo": {"owner": "me", "name": "taken"}}
    )
    assert response.status_code == 422
    assert "already exists" in response.json()["detail"]


def test_create_needs_github_and_a_valid_name(client, gh, respx_mock):
    assert (
        _post(
            client, "/api/github/create", {"blueprint": _bp(), "repo": {"owner": "me", "name": "x"}}
        ).status_code
        == 401
    )
    _connect(client, respx_mock)
    bad = _post(
        client,
        "/api/github/create",
        {"blueprint": _bp(), "repo": {"owner": "me", "name": "no spaces"}},
    )
    assert bad.status_code == 400


def test_github_login_is_off_without_credentials(client, settings):  # noqa: F811
    settings.GITHUB_CLIENT_ID = ""
    assert client.get("/api/github/login").status_code == 503
    assert client.get("/api/config").json()["github_enabled"] is False


# -- custom stages, ship fields, payout blocks, starter site ---------------------------


def _custom_bp():
    bp = _bp()
    bp["reviews"] = {
        "mode": "own",
        "reviewers": ["U0REVIEW1", "U0REVIEW2"],
        "stages": [
            "fraud",
            "first_pass",
            {"key": "demo_call", "label": "Demo call", "kind": "check", "admins_only": True},
            "second_pass",
        ],
        "require_nda": False,
    }
    bp["ship_fields"] = [
        {"key": "video", "label": "Demo video", "type": "url", "required": True},
        {"key": "country", "label": "Country", "type": "select", "options": ["IN", "US"]},
    ]
    bp["payouts"] = {
        "blocks": [
            {"type": "bonus", "amount": 10, "label": "Launch bonus", "when": "first_ship"},
            {"type": "quality"},
            {"type": "cap", "max": 500},
        ]
    }
    bp["frontend"] = {
        "enabled": True,
        "accent": "#2563eb",
        "logo": "🚀",
        "theme": "dark",
        "hero_title": "Ship a game.|Get a console.",
        "sections": {"shop": True, "wallet": False, "rules": True},
    }
    return bp


def test_custom_choices_reach_ysws_json():
    ysws, errors = to_ysws(_custom_bp())
    assert errors == []
    assert ysws["reviews"]["stages"][2]["key"] == "demo_call"
    assert ysws["ship_fields"][0]["key"] == "video"
    assert [b["type"] for b in ysws["payouts"]["blocks"]] == ["bonus", "quality", "cap"]
    # Blocks decide which multipliers are on.
    assert ysws["multipliers"]["quality"]["enabled"] is True
    assert ysws["multipliers"]["first_ship"]["enabled"] is False
    assert ysws["multipliers"]["events"] is False


def test_bad_custom_choices_are_reported():
    bp = _custom_bp()
    bp["ship_fields"].append({"key": "Bad Key", "label": "x"})
    bp["payouts"]["blocks"].append({"type": "teleport"})
    bp["frontend"]["accent"] = "orange"
    _, errors = to_ysws(bp)
    text = " ".join(errors)
    assert "ship_fields[2].key" in text and "payouts.blocks[3].type" in text
    assert "frontend.accent" in text


def test_starter_site_is_generated_with_its_settings():
    bp = _custom_bp()
    ysws, _ = to_ysws(bp)
    files = render(bp, ysws)
    assert {"site/index.html", "site/app.js", "site/app.css"} <= set(files)
    index = files["site/index.html"].decode()
    assert "<title>Pixel Forge</title>" in index
    config = json.loads(index.split('id="site-config">')[1].split("</script>")[0])
    assert config["accent"] == "#2563eb" and config["theme"] == "dark"
    assert config["sections"] == {"shop": True, "wallet": False, "rules": True}
    readme = files["README.md"].decode()
    assert "Demo call" in readme and "Demo video (required)" in readme
    assert "+10 Launch bonus → quality score → cap at 500" in readme

    bp["frontend"]["enabled"] = False
    assert "site/index.html" not in render(bp, to_ysws(bp)[0])


def test_starter_config_cannot_break_out_of_its_script_tag():
    bp = _custom_bp()
    bp["frontend"]["hero_title"] = "</script><script>alert(1)</script>"
    ysws, _ = to_ysws(bp)
    index = render(bp, ysws)["site/index.html"].decode()
    assert "</script><script>alert" not in index


def test_login_asks_for_the_workflow_permission(client, gh):
    start = client.get("/api/github/login")
    assert "workflow" in start["Location"]


def test_create_stops_before_making_a_repo_without_the_workflow_permission(client, gh, respx_mock):
    _connect(client, respx_mock)
    respx_mock.get(f"{API}/user").mock(return_value=_me("repo, read:org"))
    create = respx_mock.post(f"{API}/user/repos")
    response = _post(
        client,
        "/api/github/create",
        {"blueprint": _bp(), "repo": {"owner": "me", "name": "new-one"}},
    )
    assert response.status_code == 401 and response.json()["code"] == "github_scope"
    assert not create.called
    assert client.get("/api/github/me").json() == {"connected": False}


def test_a_failed_push_names_the_repo_it_left_behind(client, gh, respx_mock):
    _connect(client, respx_mock)
    respx_mock.get(f"{API}/user").mock(return_value=_me())
    respx_mock.post(f"{API}/user/repos").mock(
        return_value=httpx.Response(201, json={"full_name": "me/half", "default_branch": "main"})
    )
    respx_mock.get(f"{API}/repos/me/half/git/ref/heads/main").mock(
        return_value=httpx.Response(200, json={"object": {"sha": "base"}})
    )
    respx_mock.post(f"{API}/repos/me/half/git/blobs").mock(
        return_value=httpx.Response(201, json={"sha": "blob"})
    )
    respx_mock.post(f"{API}/repos/me/half/git/trees").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )
    response = _post(
        client, "/api/github/create", {"blueprint": _bp(), "repo": {"owner": "me", "name": "half"}}
    )
    assert response.status_code == 502
    assert "me/half was created" in response.json()["detail"]


def test_signing_in_again_drops_the_previous_github_connection(client, gh, respx_mock, settings):
    # A shared browser: whoever signs in next must not inherit the last
    # person's GitHub token.
    _connect(client, respx_mock)
    assert github.SESSION_TOKEN in client.session
    settings.BUILDER_DEV_LOGIN = True
    assert _post(client, "/api/auth/dev-login", {}).status_code == 200
    assert github.SESSION_TOKEN not in client.session


def test_repo_owner_must_be_a_github_name(client, gh, respx_mock):
    _connect(client, respx_mock)
    for owner in ("../user", "a/b", "", "-x"):
        response = _post(
            client,
            "/api/github/create",
            {"blueprint": _bp(), "repo": {"owner": owner, "name": "x"}},
        )
        assert response.status_code == 400 and response.json()["errors"] == ["repo.owner"], owner


def test_a_pipeline_needs_a_reviewer_per_review_stage(client):
    final = {"key": "final_look", "label": "Final look", "kind": "review"}
    stages = ["fraud", "first_pass", "second_pass", final]
    short = _bp(reviews={"mode": "own", "stages": stages, "reviewers": ["U0REVIEW1", "U0REVIEW2"]})
    errors = _post(client, "/api/validate", {"blueprint": short}).json()["errors"]
    assert any("3 review stages need at least 3 reviewers" in e for e in errors)
    team = ["U0REVIEW1", "U0REVIEW2", "third@example.com"]
    enough = _bp(reviews={"mode": "own", "stages": stages, "reviewers": team})
    assert _post(client, "/api/validate", {"blueprint": enough}).json()["errors"] == []
    # Duplicates and junk don't count.
    dupes = _bp(reviews={"mode": "own", "stages": stages, "reviewers": ["U0REVIEW1"] * 3})
    assert _post(client, "/api/validate", {"blueprint": dupes}).json()["errors"]


def test_the_old_default_accent_becomes_hack_club_red():
    from forge.blueprint import merged

    assert merged({"frontend": {"accent": "#EA580C"}})["frontend"]["accent"] == "#ec3750"
    assert merged({"frontend": {"accent": "#123456"}})["frontend"]["accent"] == "#123456"
