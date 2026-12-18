"""Request metadata helpers shared by the audit log and the rate limiter."""

from __future__ import annotations

import ipaddress
from typing import Any

from django.conf import settings


def client_ip(request: Any) -> str | None:
    """Return the caller's IP as a normalised string, or ``None``.

    ``X-Forwarded-For`` and ``CF-Connecting-IP`` are only trusted when the
    deployment says it sits behind Cloudflare (``TRUST_CLOUDFLARE_IP``);
    otherwise a client could pick its own rate-limit bucket by spoofing a
    header.
    """
    candidates: list[str] = []
    if getattr(settings, "TRUST_CLOUDFLARE_IP", False):
        candidates.append(request.META.get("HTTP_CF_CONNECTING_IP", ""))
    candidates.append(request.META.get("REMOTE_ADDR", ""))

    for candidate in candidates:
        candidate = (candidate or "").strip()
        if not candidate:
            continue
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            continue
    return None


def user_agent(request: Any) -> str:
    return (request.META.get("HTTP_USER_AGENT", "") or "")[:256]
