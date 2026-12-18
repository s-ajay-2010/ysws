"""Hackatime linking endpoints.

The OAuth endpoints are plain Django views (they answer with redirects), like
the sign-in flow; the account endpoints are DRF views so permissions and error
bodies stay consistent with the rest of the API.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.contrib import messages
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsActiveUser
from apps.audit.services import HACKATIME_CONNECTION_FAILED, try_record_audit
from apps.common.ratelimit import ScopedRateThrottle, rate_limit
from apps.hackatime import services
from apps.hackatime.client import HackatimeError
from apps.hackatime.models import HackatimeAccount
from apps.hackatime.serializers import HackatimeAccountSerializer

logger = logging.getLogger(__name__)


def _error(code: str, message: str, status_code: int) -> JsonResponse:
    return JsonResponse({"detail": message, "code": code}, status=status_code)


# Where to send the browser after a link attempt that a page started.
SESSION_NEXT = "hackatime.next"


def _safe_next(request: HttpRequest, candidate: str | None) -> str | None:
    """``candidate`` only when it is a same-host path (no open redirects)."""
    candidate = (candidate or "").strip()
    if candidate and url_has_allowed_host_and_scheme(
        candidate, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return candidate
    return None


def _fail(request: HttpRequest, code: str, message: str) -> HttpResponse:
    try_record_audit(HACKATIME_CONNECTION_FAILED, request=request, metadata={"reason": code})
    # A page (Settings) started this attempt: go back there with the reason
    # instead of showing a bare JSON error.
    next_path = _safe_next(request, request.session.pop(SESSION_NEXT, None))
    if next_path:
        messages.error(request, message)
        return HttpResponseRedirect(next_path)
    return _error(code, message, status.HTTP_400_BAD_REQUEST)


@require_GET
@rate_limit("hackatime_connect")
def connect_view(request: HttpRequest) -> HttpResponse:
    """Send the signed-in user to Hackatime's consent screen."""
    if not request.user.is_authenticated:
        return _error("unauthenticated", "Sign in first.", status.HTTP_401_UNAUTHORIZED)
    next_path = _safe_next(request, request.GET.get("next"))
    try:
        url = services.start_connection(request=request)
    except HackatimeError as exc:
        if next_path:
            messages.error(request, exc.message)
            return HttpResponseRedirect(next_path)
        return _error(exc.code, exc.message, status.HTTP_503_SERVICE_UNAVAILABLE)
    if next_path:
        request.session[SESSION_NEXT] = next_path
    else:
        request.session.pop(SESSION_NEXT, None)
    return HttpResponseRedirect(url)


@require_GET
@rate_limit("hackatime_callback")
def callback_view(request: HttpRequest) -> HttpResponse:
    """Finish a link attempt: verify single-use state, then exchange the code."""
    if not request.user.is_authenticated:
        return _error("unauthenticated", "Sign in first.", status.HTTP_401_UNAUTHORIZED)
    if request.GET.get("error"):
        return _fail(request, "oauth_error", "Hackatime denied the connection.")

    code = request.GET.get("code", "")
    state = request.GET.get("state", "")
    if not code or not state:
        return _fail(request, "bad_request", "Missing code or state.")

    try:
        services.complete_connection(user=request.user, code=code, state=state, request=request)
    except services.StateMismatch:
        return _fail(request, "state_mismatch", "This connection attempt expired.")
    except services.IdentityInUse:
        return _fail(
            request,
            "identity_in_use",
            "That Hackatime account is already connected to another account.",
        )
    except HackatimeError as exc:
        logger.warning("hackatime link failed: %s", exc.code)
        return _fail(request, "connection_failed", "Hackatime connection failed.")
    next_path = _safe_next(request, request.session.pop(SESSION_NEXT, None))
    if next_path:
        messages.success(request, "Hackatime is connected.")
        return HttpResponseRedirect(next_path)
    return HttpResponseRedirect(settings.AUTH_POST_LOGIN_REDIRECT)


class HackatimeAccountView(APIView):
    permission_classes = [IsAuthenticated, IsActiveUser]

    def get(self, request):
        account = get_object_or_404(HackatimeAccount, user=request.user)
        return Response(HackatimeAccountSerializer(account).data)


class HackatimeDisconnectView(APIView):
    permission_classes = [IsAuthenticated, IsActiveUser]

    def post(self, request):
        services.disconnect(user=request.user, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class HackatimeSyncView(APIView):
    permission_classes = [IsAuthenticated, IsActiveUser]
    throttle_classes = [ScopedRateThrottle]
    rate_limit_scope = "hackatime_sync"

    def post(self, request):
        try:
            return Response(services.sync_stats(user=request.user))
        except services.NotLinked as exc:
            return Response(
                {"detail": str(exc), "code": "not_linked"}, status=status.HTTP_404_NOT_FOUND
            )
        except HackatimeError as exc:
            logger.warning("hackatime sync failed: %s", exc.code)
            return Response(
                {"detail": "Hackatime is unavailable.", "code": "sync_failed"},
                status=status.HTTP_502_BAD_GATEWAY,
            )
