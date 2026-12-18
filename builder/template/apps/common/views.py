"""Health check endpoint.

Deliberately unauthenticated and cheap: one ``SELECT 1`` plus one cache round
trip. Returns 503 when a dependency is down so orchestrators can act on it.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.core.cache import cache
from django.db import connections
from django.http import HttpRequest, JsonResponse

logger = logging.getLogger(__name__)

_CACHE_KEY = "healthcheck:ping"
_CACHE_TTL_SECONDS = 10


def health(request: HttpRequest) -> JsonResponse:
    checks: dict[str, str] = {}
    healthy = True

    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        checks["database"] = "ok"
    except Exception:  # pragma: no cover - exercised by failure injection only
        logger.exception("health check failed: database")
        checks["database"] = "error"
        healthy = False

    try:
        cache.set(_CACHE_KEY, "1", timeout=_CACHE_TTL_SECONDS)
        checks["cache"] = "ok" if cache.get(_CACHE_KEY) == "1" else "error"
    except Exception:  # pragma: no cover - exercised by failure injection only
        logger.exception("health check failed: cache")
        checks["cache"] = "error"
    healthy = healthy and checks.get("cache") == "ok"

    return JsonResponse(
        {
            "status": "ok" if healthy else "degraded",
            "checks": checks,
            "release": settings.RELEASE,
        },
        status=200 if healthy else 503,
    )
