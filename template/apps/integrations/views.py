"""Inbound Slack endpoints."""

from __future__ import annotations

import json
import logging

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.integrations.slack import verify_signature
from apps.program.conf import live

logger = logging.getLogger(__name__)


@csrf_exempt
@require_POST
def slack_events(request: HttpRequest) -> HttpResponse:
    """Receive Slack event deliveries, verifying the signing secret."""
    signing_secret = live.SLACK_SIGNING_SECRET or ""
    timestamp = request.headers.get("X-Slack-Request-Timestamp", "")
    signature = request.headers.get("X-Slack-Signature", "")
    if not verify_signature(signing_secret, timestamp, request.body, signature):
        return JsonResponse(
            {"detail": "Invalid signature.", "code": "invalid_signature"}, status=401
        )

    try:
        payload = json.loads(request.body or b"{}")
    except ValueError:
        return JsonResponse({"detail": "Invalid JSON.", "code": "invalid_json"}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"detail": "Invalid JSON.", "code": "invalid_json"}, status=400)

    # URL verification challenge.
    if payload.get("type") == "url_verification":
        return JsonResponse({"challenge": payload.get("challenge", "")})

    # Acknowledge; real handling would dispatch here.
    return JsonResponse({"ok": True})


@csrf_exempt
@require_POST
def slack_interactive(request: HttpRequest) -> HttpResponse:
    signing_secret = live.SLACK_SIGNING_SECRET or ""
    timestamp = request.headers.get("X-Slack-Request-Timestamp", "")
    signature = request.headers.get("X-Slack-Signature", "")
    if not verify_signature(signing_secret, timestamp, request.body, signature):
        return JsonResponse(
            {"detail": "Invalid signature.", "code": "invalid_signature"}, status=401
        )
    return JsonResponse({"ok": True})
