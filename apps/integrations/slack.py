"""Slack integration: verifying requests that Slack sends to us.

Only inbound requests (events and slash commands) are handled, so all that is
needed is the signing-secret check. Nothing here sends messages to Slack.
"""

from __future__ import annotations

import hashlib
import hmac
import time


def verify_signature(signing_secret: str, timestamp: str, body: bytes, signature: str) -> bool:
    """True when ``signature`` is Slack's v0 signature of ``body`` and is fresh (5 min)."""
    if not signing_secret or not timestamp or not signature:
        return False
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs(time.time() - ts) > 300:
        return False
    # Sign the raw bytes Slack sent: decoding first would let different
    # invalid-UTF-8 bodies share one signature.
    base = f"v0:{timestamp}:".encode() + body
    digest = "v0=" + hmac.new(signing_secret.encode(), base, hashlib.sha256).hexdigest()
    # Compare bytes: a non-ASCII header makes compare_digest raise on str.
    return hmac.compare_digest(digest.encode(), signature.encode())
