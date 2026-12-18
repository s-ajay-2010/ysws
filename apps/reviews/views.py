"""Ari's decision webhook.

A plain Django view on purpose: it authenticates the sender with an HMAC
signature instead of a session, and it must never be reached through DRF's
session authentication.
"""

from __future__ import annotations

import json
import logging

from django.conf import settings
from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.reviews import ari, services

logger = logging.getLogger(__name__)

# Ari caps webhook bodies at 256 KiB; anything larger is not a real delivery.
MAX_BODY_BYTES = 256 * 1024


def _error(code: str, message: str, status: int) -> JsonResponse:
    return JsonResponse({"detail": message, "code": code}, status=status)


@csrf_exempt
@require_POST
def ari_webhook(request: HttpRequest) -> JsonResponse:
    """Verify and apply one delivery. Ari retries anything but a 2xx."""
    if not settings.ARI_WEBHOOK_SECRET:
        return _error("not_configured", "Ari webhooks are not configured.", 503)

    raw_body = request.body
    if len(raw_body) > MAX_BODY_BYTES:
        return _error("too_large", "Payload is too large.", 413)

    delivery_id = request.headers.get(ari.DELIVERY_HEADER, "")
    if not ari.verify_delivery(
        raw_body=raw_body,
        timestamp=request.headers.get(ari.TIMESTAMP_HEADER, ""),
        delivery_id=delivery_id,
        signature=request.headers.get(ari.SIGNATURE_HEADER, ""),
    ):
        logger.warning("ari webhook rejected: bad signature")
        return _error("invalid_signature", "Invalid signature.", 401)

    try:
        payload = json.loads(raw_body)
    except ValueError:
        return _error("invalid_json", "Invalid JSON.", 400)
    if not isinstance(payload, dict) or not payload.get("event") or not payload.get("external_id"):
        return _error("invalid_payload", "Missing event or external_id.", 422)

    result = services.apply_ari_event(payload, delivery_id=delivery_id)
    return JsonResponse({"ok": True, "handled": result.handled, "duplicate": result.duplicate})
