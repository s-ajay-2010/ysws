"""JSON endpoints and the page shell for the React app (``frontend/``).

* ``GET /api/v1/session`` - one public call that tells the app everything it
  needs to draw its first screen: the program, its rules, whether the shop is
  open, who is signed in (or ``null``) and a CSRF token. The CSRF cookie is
  HttpOnly, so this is the only way a script can learn the token.
* ``GET /api/v1/hackatime/projects`` - the signed-in user's Hackatime projects
  (time since ``HACKATIME_START_DATE``), for the "which projects count" picker.
* ``GET /app/...`` - the built app's ``index.html`` for every client-side route.
"""

from __future__ import annotations

import logging
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.db.models import Sum
from django.http import HttpRequest, HttpResponse
from django.middleware.csrf import get_token
from django.views.decorators.http import require_GET
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from apps.accounts.permissions import IsActiveUser
from apps.accounts.serializers import UserSerializer
from apps.common.ratelimit import ScopedRateThrottle
from apps.hackatime import services as hackatime_services
from apps.hackatime.client import HackatimeError
from apps.hackatime.models import HackatimeAccount
from apps.ledger.models import LedgerEntry
from apps.program.conf import live
from apps.projects import fields as ship_fields
from apps.shop.services import shop_is_open

logger = logging.getLogger(__name__)

SPA_INDEX = Path(settings.BASE_DIR) / "frontend" / "dist" / "index.html"
# The starter site from the YSWS Builder wins when there's no React build.
SITE_INDEX = Path(settings.BASE_DIR) / "site" / "index.html"


def _program() -> dict:
    p = live.PROGRAM
    return {
        "name": p.name,
        "slug": p.slug,
        "tagline": p.tagline,
        "currency_name": p.currency_name,
        "currency_symbol": p.currency_symbol,
        "track": p.track,
        "contact_email": p.contact_email,
        "slack_channel": p.slack_channel,
    }


def _rules() -> dict:
    return {
        "lang_required": list(live.LANG_REQUIRED),
        "lang_min_ratio": live.LANG_MIN_RATIO,
        "lang_capped": list(live.LANG_CAPPED),
        "lang_capped_max_ratio": live.LANG_CAPPED_MAX_RATIO,
        "source_extensions": list(live.SOURCE_EXTENSIONS),
        "min_source_files": live.MIN_SOURCE_FILES,
        "min_ship_hours": live.MIN_SHIP_HOURS,
        "currency_per_hour": live.CURRENCY_PER_HOUR,
        "max_hours_per_project": live.MAX_HOURS_PER_PROJECT,
        "require_verification": live.REQUIRE_VERIFICATION,
        "hackatime_start_date": (
            live.HACKATIME_START_DATE.isoformat() if live.HACKATIME_START_DATE else None
        ),
        "ship_fields": ship_fields.public(),
    }


def _user(request: HttpRequest) -> dict | None:
    user = request.user
    if not user.is_authenticated or not user.is_active or user.is_banned:
        return None
    data = UserSerializer(user).data
    balance = LedgerEntry.objects.filter(user=user).aggregate(total=Sum("amount"))["total"]
    account = HackatimeAccount.objects.filter(user=user).first()
    data.update(
        balance=int(balance or 0),
        avatar_url=user.avatar_url,
        can_review=user.can_review,
        is_admin=user.is_admin_role,
        hackatime_connected=bool(account and account.access_token),
    )
    return data


@api_view(["GET"])
@permission_classes([AllowAny])
def session(request):
    return Response(
        {
            "program": _program(),
            "rules": _rules(),
            "shop_open": shop_is_open(),
            "allow_signups": live.ALLOW_SIGNUPS,
            "user": _user(request),
            # Flash messages left by redirect flows (e.g. Hackatime connect);
            # reading them here consumes them, as a server-rendered page would.
            "messages": [
                {"level": m.level_tag, "text": str(m)}
                for m in messages.get_messages(request._request)
            ],
            "csrf_token": get_token(request),
        }
    )


class _HackatimeListThrottle(ScopedRateThrottle):
    scope = "hackatime_sync"


@api_view(["GET"])
@permission_classes([IsAuthenticated, IsActiveUser])
@throttle_classes([_HackatimeListThrottle])
def hackatime_projects(request):
    try:
        projects = hackatime_services.list_projects(user=request.user)
    except hackatime_services.NotLinked:
        return Response(
            {"detail": "Connect Hackatime first.", "code": "hackatime_not_linked"},
            status=status.HTTP_409_CONFLICT,
        )
    except HackatimeError as exc:
        logger.warning("hackatime project list failed: %s", exc.code)
        return Response(
            {"detail": "Hackatime isn't answering right now.", "code": "hackatime_unavailable"},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return Response(
        [
            {"name": p.name, "total_seconds": p.total_seconds}
            for p in sorted(projects, key=lambda p: -p.total_seconds)
        ]
    )


@require_GET
def spa(request: HttpRequest, path: str = "") -> HttpResponse:
    """The React app. Every ``/app/...`` route gets the same page; the app routes."""
    try:
        html = (
            SPA_INDEX if SPA_INDEX.exists() or not SITE_INDEX.exists() else SITE_INDEX
        ).read_text()
    except FileNotFoundError:
        return HttpResponse(
            "The React app isn't built. Run: cd frontend && npm install && npm run build",
            status=503,
            content_type="text/plain",
        )
    response = HttpResponse(html)
    response["Cache-Control"] = "no-cache"
    return response
