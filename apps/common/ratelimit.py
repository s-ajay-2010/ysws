"""Shared-cache rate limiting.

Counters live in the configured cache - the database cache by default, Redis
when ``REDIS_URL`` is set - never in process memory, so a limit is enforced
across every server process.

Identity is the signed-in user, falling back to a hashed client IP, so one
abusive source cannot exhaust another user's budget and the cache never stores
a raw address.

A cache outage must not take the site down: the limiter logs and allows the
request (the health endpoint reports the degraded cache separately).
"""

from __future__ import annotations

import hashlib
import ipaddress
import logging
from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest, JsonResponse
from rest_framework.exceptions import Throttled
from rest_framework.throttling import BaseThrottle

from apps.common.request import client_ip

logger = logging.getLogger(__name__)


def _limit_for(scope: str) -> tuple[int, int]:
    """Return ``(limit, window_seconds)`` for ``scope``."""
    try:
        limit, window = settings.RATE_LIMITS[scope]
    except KeyError as exc:  # programming error, not a runtime condition
        raise KeyError(f"Unregistered rate limit scope {scope!r}") from exc
    return int(limit), int(window)


@dataclass(frozen=True, slots=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int


def identity_for(request: HttpRequest) -> str:
    """Stable, non-reversible bucket key for the caller."""
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return f"user:{user.pk}"
    ip = client_ip(request)
    if ip is None:
        return "anon:unknown"
    address = ipaddress.ip_address(ip)
    if address.version == 6 and not address.ipv4_mapped:
        # One IPv6 client usually holds a whole /64, so bucket by that rather
        # than letting each address get a fresh allowance.
        ip = str(ipaddress.ip_network(f"{ip}/64", strict=False))
    digest = hashlib.sha256(ip.encode("utf-8")).hexdigest()[:32]
    return f"ip:{digest}"


def _cache_key(scope: str, identity: str) -> str:
    return f"rl:{scope}:{identity}"


def _increment(key: str, window: int) -> int:
    if cache.add(key, 1, timeout=window):
        return 1
    try:
        return int(cache.incr(key))
    except ValueError:
        # The key expired between add() and incr(); start a new window.
        cache.add(key, 1, timeout=window)
        return 1


def _retry_after(key: str, window: int) -> int:
    try:
        ttl = cache.ttl(key)
    except Exception:  # pragma: no cover - backend without ttl support
        ttl = None
    if not isinstance(ttl, int) or ttl < 0:
        return window
    return max(1, ttl)


def check_rate_limit(request: HttpRequest, scope: str) -> RateLimitResult:
    """Count this request against ``scope`` and report whether it may proceed."""
    limit, window = _limit_for(scope)
    key = _cache_key(scope, identity_for(request))
    try:
        count = _increment(key, window)
    except Exception:  # pragma: no cover - cache outage
        logger.warning("rate limit cache unavailable; allowing request", extra={"scope": scope})
        return RateLimitResult(allowed=True, limit=limit, remaining=limit, retry_after=0)

    if count > limit:
        return RateLimitResult(
            allowed=False,
            limit=limit,
            remaining=0,
            retry_after=_retry_after(key, window),
        )
    return RateLimitResult(
        allowed=True, limit=limit, remaining=max(0, limit - count), retry_after=0
    )


def too_many_requests(result: RateLimitResult, message: str) -> JsonResponse:
    response = JsonResponse(
        {"detail": message, "code": "rate_limited"},
        status=429,
    )
    response["Retry-After"] = str(result.retry_after)
    response["X-RateLimit-Limit"] = str(result.limit)
    response["X-RateLimit-Remaining"] = "0"
    return response


def rate_limit(scope: str) -> Callable:
    """Decorator for plain Django views (OAuth redirect endpoints)."""

    def decorator(view: Callable) -> Callable:
        @wraps(view)
        def wrapper(request: HttpRequest, *args: Any, **kwargs: Any):
            result = check_rate_limit(request, scope)
            if not result.allowed:
                return too_many_requests(
                    result,
                    "Too many attempts. Please wait and try again.",
                )
            return view(request, *args, **kwargs)

        return wrapper

    return decorator


class ScopedRateThrottle(BaseThrottle):
    """DRF throttle driven by the same scopes as :func:`rate_limit`.

    Set ``rate_limit_scope`` on the view, or assign ``scope`` on the instance.
    """

    scope: str | None = None

    def allow_request(self, request, view) -> bool:
        scope = getattr(view, "rate_limit_scope", None) or self.scope
        if not scope:
            return True
        result = check_rate_limit(request, scope)
        if result.allowed:
            return True
        raise Throttled(
            wait=result.retry_after,
            detail=f"Rate limit exceeded for {scope}. Retry in {result.retry_after}s.",
        )


class DefaultApiThrottle(ScopedRateThrottle):
    """Baseline limit for every API view without a stricter scope of its own."""

    scope = "api_default"
