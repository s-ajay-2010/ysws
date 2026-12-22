"""Reading another review platform's docs (the Claude call is mocked)."""

from __future__ import annotations

import json

import httpx
import pytest

from forge import platform_docs
from forge.blueprint import to_ysws
from forge.render import render
from tests.test_builder import _bp, _post

pytestmark = pytest.mark.django_db

DOCS = "# ShipCheck API\n\n" + "POST /programs/{id}/submissions with a bearer token. " * 10

ANALYSIS = platform_docs.PlatformAnalysis(
    platform_name="ShipCheck",
    summary="Projects are posted to ShipCheck; decisions come back by webhook.",
    auth="Authorization: Bearer <PROGRAM_TOKEN>",
    submit=platform_docs.Endpoint(
        method="POST", url="/programs/{program_id}/submissions", purpose="Submit a project"
    ),
    submit_fields=[
        platform_docs.FieldMapping(platform_field="title", source="project.name", required=True),
        platform_docs.FieldMapping(platform_field="video", source="extra.video", required=False),
    ],
    decision_mechanism="webhook",
    webhook_events=["submission.decided"],
    webhook_verification="HMAC-SHA256 of the body in X-ShipCheck-Signature",
    polling=None,
    status_mapping=[platform_docs.StatusMapping(platform_status="accepted", our_status="approved")],
    hours_field="awarded_minutes",
    other_endpoints=[],
    env_vars=[platform_docs.EnvVar(name="SHIPCHECK_TOKEN", purpose="Bearer token")],
    next_steps=["Add a ShipCheck client next to apps/reviews/ari.py"],
    warnings=["Retries aren't idempotent"],
)


LLM = "https://llm.example.test/v1"


def _reply(content: str, status: int = 200):
    return httpx.Response(
        status,
        json={"choices": [{"message": {"content": content}, "finish_reason": "stop"}]},
    )


@pytest.fixture
def llm(settings, respx_mock):
    settings.LLM_BASE_URL = LLM
    settings.LLM_API_KEY = "test-key"
    settings.LLM_MODEL = "moonshotai/kimi-k3.1-pro"
    route = respx_mock.post(f"{LLM}/chat/completions").mock(
        return_value=_reply("```json\n" + ANALYSIS.model_dump_json() + "\n```")
    )
    return route


def test_docs_are_analyzed_into_checked_json(client, llm):
    response = _post(
        client,
        "/api/review-platform/analyze",
        {"markdown": DOCS, "ship_fields": [{"key": "video"}]},
    )
    assert response.status_code == 200, response.json()
    data = response.json()
    assert data["model"] == "moonshotai/kimi-k3.1-pro"
    assert data["analysis"]["platform_name"] == "ShipCheck"
    sent = json.loads(llm.calls[0].request.content)
    assert llm.calls[0].request.headers["authorization"] == "Bearer test-key"
    assert sent["model"] == "moonshotai/kimi-k3.1-pro"
    assert sent["response_format"]["type"] == "json_schema"
    assert "extra.video" in sent["messages"][0]["content"]
    assert "<platform_docs>" in sent["messages"][1]["content"]


def test_falls_back_to_plain_json_when_schemas_are_refused(client, llm):
    llm.side_effect = [
        httpx.Response(400, json={"error": "bad"}),
        _reply(ANALYSIS.model_dump_json()),
    ]
    assert _post(client, "/api/review-platform/analyze", {"markdown": DOCS}).status_code == 200
    assert json.loads(llm.calls[1].request.content)["response_format"] == {"type": "json_object"}


def test_unusable_replies_and_rejected_keys(client, llm):
    llm.return_value = _reply("Sorry, I can't help with that.")
    bad = _post(client, "/api/review-platform/analyze", {"markdown": DOCS})
    assert bad.status_code == 422 and bad.json()["code"] == "incomplete"
    llm.return_value = httpx.Response(401, json={})
    rejected = _post(client, "/api/review-platform/analyze", {"markdown": DOCS})
    assert rejected.status_code == 503 and rejected.json()["code"] == "analysis_disabled"


def test_too_short_and_too_long(client, llm):
    assert _post(client, "/api/review-platform/analyze", {"markdown": "hi"}).status_code == 400
    big = "x" * (platform_docs.MAX_DOC_CHARS + 1)
    assert _post(client, "/api/review-platform/analyze", {"markdown": big}).status_code in (
        400,
        413,
    )


def test_off_without_a_key_and_needs_an_account(client, settings):
    settings.LLM_API_KEY = ""
    off = _post(client, "/api/review-platform/analyze", {"markdown": DOCS})
    assert off.status_code == 503 and off.json()["code"] == "analysis_disabled"
    from django.test import Client

    anonymous = Client(enforce_csrf_checks=True)
    assert _post(anonymous, "/api/review-platform/analyze", {"markdown": DOCS}).status_code == 401


def test_analyses_are_rate_limited(client, llm, settings):
    settings.PLATFORM_ANALYSES_PER_HOUR = 2
    for _ in range(2):
        assert _post(client, "/api/review-platform/analyze", {"markdown": DOCS}).status_code == 200
    assert _post(client, "/api/review-platform/analyze", {"markdown": DOCS}).status_code == 429


def test_the_plan_goes_into_the_repo():
    bp = _bp()
    bp["reviews"] = {
        "mode": "other",
        "platform": ANALYSIS.model_dump(),
        "require_nda": False,
        "reviewers": ["U0REVIEW1", "U0REVIEW2"],
    }
    ysws, errors = to_ysws(bp)
    assert errors == []
    assert ysws["reviews"]["mode"] == "own"  # runs its own reviews until it's wired in
    assert "platform" not in ysws["reviews"]
    files = render(bp, ysws)
    assert json.loads(files["review_platform.json"])["platform_name"] == "ShipCheck"
    plan = files["docs/REVIEW_PLATFORM.md"].decode()
    assert "# Connecting ShipCheck" in plan
    assert "`POST /programs/{program_id}/submissions`" in plan
    assert "| `title` | `project.name` | yes |" in plan
    assert "SHIPCHECK_TOKEN" in plan


def test_other_mode_needs_an_analysis():
    bp = _bp()
    bp["reviews"] = {"mode": "other", "platform": None}
    _, errors = to_ysws(bp)
    assert any(e.startswith("reviews.platform") for e in errors)


def test_starter_preview_serves_the_site_files(client):
    data = client.get("/api/starter-preview").json()
    assert "site-config" in data["html"] and "--accent" in data["css"] and "route()" in data["js"]


def test_the_limit_is_kept_in_the_database(client, llm, settings, account):
    # Serverless instances don't share memory, so the count lives in the database.
    from forge.models import AnalysisUse

    settings.PLATFORM_ANALYSES_PER_HOUR = 1
    assert _post(client, "/api/review-platform/analyze", {"markdown": DOCS}).status_code == 200
    assert AnalysisUse.objects.filter(account=account).count() == 1
    from django.core.cache import cache

    cache.clear()
    assert _post(client, "/api/review-platform/analyze", {"markdown": DOCS}).status_code == 429
