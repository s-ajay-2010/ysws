"""Has this person signed the current Hack Club NDA?

Asks the Hack Club NDA service (``NDA_API_BASE``):
``GET /api/v1/nda_status/<Slack id or URL-encoded email>`` answers
``{"status": "signed" | "not_signed", ...}``. Slack ids are tried first, then
the email (the service also matches verified account emails).

Answers are cached (``NDA_SIGNED_CACHE_SECONDS`` / ``NDA_UNSIGNED_CACHE_SECONDS``)
because the service allows 10 requests a second per IP. When it can't be
reached the check fails closed: :class:`NdaUnavailable`.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import quote

import httpx
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)
_SLACK_ID = re.compile(r"^[UW][A-Z0-9]{2,30}$")


class NdaUnavailable(Exception):
    """The NDA service didn't give an answer (down, rate limited, misconfigured)."""


def _lookup(info: str) -> str:
    """``signed``, ``not_signed`` or ``invalid`` for one Slack id or email."""
    key = f"nda:{info.lower()}"
    cached = cache.get(key)
    if cached:
        return cached
    base = (settings.NDA_API_BASE or "").rstrip("/")
    if not base:
        raise NdaUnavailable("NDA_API_BASE isn't set")
    url = f"{base}/api/v1/nda_status/{quote(info, safe='')}"
    try:
        response = httpx.get(
            url,
            headers={"Accept": "application/json", "User-Agent": "ysws-backend"},
            timeout=settings.NDA_TIMEOUT_SECONDS,
            follow_redirects=False,
        )
    except httpx.HTTPError as exc:
        raise NdaUnavailable("the NDA service is unreachable") from exc
    if response.status_code == 400:
        return "invalid"
    if response.status_code != 200:
        logger.warning("nda status lookup failed", extra={"status": response.status_code})
        raise NdaUnavailable(f"the NDA service answered {response.status_code}")
    try:
        status = str(response.json().get("status") or "")
    except (ValueError, AttributeError):
        raise NdaUnavailable("the NDA service sent something unreadable") from None
    result = "signed" if status == "signed" else "not_signed"
    ttl = (
        settings.NDA_SIGNED_CACHE_SECONDS
        if result == "signed"
        else settings.NDA_UNSIGNED_CACHE_SECONDS
    )
    if ttl:
        cache.set(key, result, ttl)
    return result


def has_signed(user) -> bool:
    identifiers = []
    if user.slack_id and _SLACK_ID.match(user.slack_id):
        identifiers.append(user.slack_id)
    if user.email:
        identifiers.append(user.email)
    for info in identifiers:
        if _lookup(info) == "signed":
            return True
    return False
