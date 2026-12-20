"""Reading another review platform's docs (the Claude call is mocked)."""

from __future__ import annotations

import json
from types import SimpleNamespace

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


class FakeMessages:
    def __init__(self, sink, stop_reason="end_turn"):
        self.sink = sink
        self.stop_reason = stop_reason

    def parse(self, **kwargs):
        self.sink.append(kwargs)
        return SimpleNamespace(stop_reason=self.stop_reason, parsed_output=ANALYSIS)


@pytest.fixture
def claude(settings, monkeypatch):
    import anthropic

    settings.ANTHROPIC_API_KEY = "test-key"  # noqa: S105
    calls: list[dict] = []
    state = {"stop_reason": "end_turn"}

    def fake_client(**_kwargs):
        return SimpleNamespace(messages=FakeMessages(calls, state["stop_reason"]))

    monkeypatch.setattr(anthropic, "Anthropic", fake_client)
    return SimpleNamespace(calls=calls, state=state)


def test_docs_are_analyzed_with_haiku_into_checked_json(client, claude):
    response = _post(
        client,
        "/api/review-platform/analyze",
        {"markdown": DOCS, "ship_fields": [{"key": "video"}]},
    )
    assert response.status_code == 200, response.json()
    data = response.json()
    assert data["model"] == "claude-haiku-5-5"
    assert data["analysis"]["platform_name"] == "ShipCheck"
    call = claude.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["output_format"] is platform_docs.PlatformAnalysis
    assert "extra.video" in call["system"]
    assert "<platform_docs>" in call["messages"][0]["content"]


def test_too_short_too_long_and_refused(client, claude, settings):
    assert _post(client, "/api/review-platform/analyze", {"markdown": "hi"}).status_code == 400
    big = "x" * (platform_docs.MAX_DOC_CHARS + 1)
    assert _post(client, "/api/review-platform/analyze", {"markdown": big}).status_code in (
        400,
        413,
    )
    claude.state["stop_reason"] = "refusal"
    refused = _post(client, "/api/review-platform/analyze", {"markdown": DOCS})
    assert refused.status_code == 422 and refused.json()["code"] == "refused"


def test_off_without_a_key_and_needs_an_account(client, settings):
    settings.ANTHROPIC_API_KEY = ""
    off = _post(client, "/api/review-platform/analyze", {"markdown": DOCS})
    assert off.status_code == 503 and off.json()["code"] == "analysis_disabled"
    from django.test import Client

    anonymous = Client(enforce_csrf_checks=True)
    assert _post(anonymous, "/api/review-platform/analyze", {"markdown": DOCS}).status_code == 401


def test_analyses_are_rate_limited(client, claude, settings):
    settings.PLATFORM_ANALYSES_PER_HOUR = 2
    for _ in range(2):
        assert _post(client, "/api/review-platform/analyze", {"markdown": DOCS}).status_code == 200
    assert _post(client, "/api/review-platform/analyze", {"markdown": DOCS}).status_code == 429


def test_the_plan_goes_into_the_repo():
    bp = _bp()
    bp["reviews"] = {"mode": "other", "platform": ANALYSIS.model_dump(), "require_nda": False}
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
