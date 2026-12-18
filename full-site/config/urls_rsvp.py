"""URLs for RSVP-only mode (RSVP_ONLY=true): the RSVP page and a health check.

Nothing else is routed - no sign-in, API, admin or shop - so every other path
is a 404.
"""

from __future__ import annotations

from django.http import HttpResponse
from django.urls import include, path

urlpatterns = [
    path("", include("apps.web.rsvp_urls")),
    path("healthz", lambda request: HttpResponse("ok", content_type="text/plain")),
]
