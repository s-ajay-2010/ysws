"""Middleware: request ids and maintenance mode."""

from __future__ import annotations

import re
import uuid

from django.conf import settings
from django.http import HttpRequest, HttpResponse, HttpResponseNotFound, JsonResponse

from apps.common.log_context import reset_request_id, set_request_id

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})


class BuiltWithMiddleware:
    """Mark every response as made with the YSWS Builder, when it was."""

    def __init__(self, get_response):
        self.get_response = get_response
        marker = settings.BUILT_WITH
        self.header = f"YSWS Builder; build={marker['build']}" if marker else None

    def __call__(self, request):
        response = self.get_response(request)
        if self.header:
            response.setdefault("X-Built-With", self.header)
        return response


class RequestIdMiddleware:
    """Attach a request id to logs and to the response.

    Uses the inbound ``X-Request-ID`` when it looks sane, otherwise generates
    one. The id is a correlation value only; nothing trusts it for auth.
    """

    header = "X-Request-ID"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        inbound = request.headers.get(self.header, "").strip()
        request_id = inbound if _REQUEST_ID_RE.match(inbound) else uuid.uuid4().hex
        request.request_id = request_id
        token = set_request_id(request_id)
        try:
            response = self.get_response(request)
        finally:
            reset_request_id(token)
        response[self.header] = request_id
        return response


class MaintenanceModeMiddleware:
    """Block state-changing requests during maintenance.

    Reads, health checks, admin, webhooks and auth callbacks keep working so the
    site can be inspected and inbound events are not dropped on the floor.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        flags = getattr(settings, "ENV_FLAGS", None)
        if flags is None or not flags.maintenance_mode:
            return self.get_response(request)

        if request.method in _SAFE_METHODS:
            return self.get_response(request)

        if self._is_exempt_path(request.path):
            return self.get_response(request)

        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and user.is_staff:
            return self.get_response(request)

        response = JsonResponse(
            {
                "detail": "The site is in maintenance mode. State-changing requests are paused.",
                "code": "maintenance_mode",
            },
            status=503,
        )
        response["Retry-After"] = "300"
        return response

    @staticmethod
    def _is_exempt_path(path: str) -> bool:
        return any(path.startswith(prefix) for prefix in settings.MAINTENANCE_EXEMPT_PATHS)


class SiteDisabledMiddleware:
    """When ``SITE_DISABLED`` is set, serve only the root page.

    Every other path returns 404 so the site appears to be gone, while the
    root path renders a small "site disabled" page.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if not getattr(settings, "SITE_DISABLED", False):
            return self.get_response(request)
        if request.path == "/":
            return self.get_response(request)
        return HttpResponseNotFound("Not found.")
