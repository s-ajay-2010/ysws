"""Has an organizer signed the current Hack Club NDA? (see the template's
``apps/reviewing/nda.py`` for the same check on reviewers)."""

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
    pass


def required() -> bool:
    """Locally (DEBUG) the check is skipped until NDA_API_BASE is set; deployed,
    a missing NDA_API_BASE keeps everyone out (fails closed)."""
    if not settings.BUILDER_REQUIRE_NDA:
        return False
    return bool(settings.NDA_API_BASE) or not settings.DEBUG


def _lookup(info: str) -> str:
    key = f"nda:{info.lower()}"
    if cached := cache.get(key):
        return cached
    if not settings.NDA_API_BASE:
        raise NdaUnavailable("NDA_API_BASE isn't set")
    url = f"{settings.NDA_API_BASE.rstrip('/')}/api/v1/nda_status/{quote(info, safe='')}"
    try:
        response = httpx.get(url, headers={"Accept": "application/json"}, timeout=5)
    except httpx.HTTPError as exc:
        raise NdaUnavailable from exc
    if response.status_code == 400:
        return "invalid"
    if response.status_code != 200:
        logger.warning("nda status lookup failed: %s", response.status_code)
        raise NdaUnavailable
    try:
        result = "signed" if response.json().get("status") == "signed" else "not_signed"
    except (ValueError, AttributeError):
        raise NdaUnavailable from None
    cache.set(key, result, 3600 if result == "signed" else 60)
    return result


def has_signed(account) -> bool:
    identifiers = []
    if account.slack_id and _SLACK_ID.match(account.slack_id):
        identifiers.append(account.slack_id)
    if account.email:
        identifiers.append(account.email)
    return any(_lookup(info) == "signed" for info in identifiers)
