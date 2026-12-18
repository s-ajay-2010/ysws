"""Ari review platform client.

Ari takes one HMAC-signed JSON body per project at
``{ARI_API_BASE}/api/ingest/{ARI_PROGRAM_ID}`` and reports decisions with
HMAC-signed webhooks. Nothing caller-supplied ever becomes part of a URL.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx
from django.conf import settings

from apps.program.conf import live

SIGNATURE_HEADER = "X-Ari-Signature"
TIMESTAMP_HEADER = "X-Ari-Timestamp"
DELIVERY_HEADER = "X-Ari-Delivery-Id"


class AriError(Exception):
    """An Ari request that could not be completed. ``code`` is client-safe."""

    def __init__(self, code: str, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class AriShip:
    id: str
    status: str  # "accepted" or "duplicate"


def sign(body: bytes, secret: str) -> str:
    """Hex HMAC-SHA256 of ``body`` under ``secret``."""
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def _ingest_url() -> str:
    base = (settings.ARI_API_BASE or "").rstrip("/")
    program = quote(str(live.ARI_PROGRAM_ID or ""), safe="")
    return f"{base}/api/ingest/{program}"


def submit_ship(payload: dict[str, Any]) -> AriShip:
    """Send one project to Ari and return its submission id."""
    secret = live.ARI_SIGNING_SECRET
    if not live.ARI_PROGRAM_ID or not secret:
        raise AriError("not_configured", "Ari review is not configured.", 503)

    # Sorted keys make the signed bytes deterministic, which keeps logs and
    # replays comparable; Ari only needs the body it receives to match.
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    headers = {"Content-Type": "application/json", SIGNATURE_HEADER: sign(body, secret)}

    try:
        with httpx.Client(timeout=settings.ARI_TIMEOUT_SECONDS, follow_redirects=False) as client:
            response = client.post(_ingest_url(), content=body, headers=headers)
    except httpx.HTTPError as exc:
        raise AriError("unavailable", "Ari is unreachable.") from exc

    if response.status_code >= 400:
        raise AriError("rejected", "Ari rejected the submission.", response.status_code)
    try:
        data = response.json()
    except ValueError as exc:
        raise AriError("invalid_response", "Ari returned invalid JSON.") from exc

    ari_id = str(data.get("id") or "") if isinstance(data, dict) else ""
    if not ari_id:
        raise AriError("invalid_response", "Ari returned no submission id.")
    return AriShip(id=ari_id, status=str(data.get("status") or ""))


def verify_delivery(*, raw_body: bytes, timestamp: str, delivery_id: str, signature: str) -> bool:
    """True when a webhook is fresh and signed with ``ARI_WEBHOOK_SECRET``.

    The signed payload is ``timestamp.delivery_id.raw_body``, so a captured
    delivery cannot be replayed with a new timestamp or against another event.
    """
    secret = live.ARI_WEBHOOK_SECRET
    if not secret or not delivery_id or not signature:
        return False
    try:
        sent_at = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs(time.time() - sent_at) > settings.ARI_WEBHOOK_TOLERANCE_SECONDS:
        return False

    signed = f"{timestamp}.{delivery_id}.".encode() + raw_body
    # Compare bytes: a non-ASCII header makes compare_digest raise on str.
    return hmac.compare_digest(sign(signed, secret).encode(), signature.strip().lower().encode())
