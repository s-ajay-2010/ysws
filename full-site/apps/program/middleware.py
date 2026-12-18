"""CSRF that also trusts the frontend origins entered in setup."""

from __future__ import annotations

from django.middleware.csrf import CsrfViewMiddleware as DjangoCsrfViewMiddleware

from apps.program.conf import live


class CsrfViewMiddleware(DjangoCsrfViewMiddleware):
    def _origin_verified(self, request) -> bool:
        if super()._origin_verified(request):
            return True
        origin = request.META.get("HTTP_ORIGIN", "")
        return bool(origin) and origin in live.FRONTEND_ORIGINS
