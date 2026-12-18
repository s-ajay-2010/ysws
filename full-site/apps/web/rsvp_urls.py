"""The web routes that exist in RSVP-only mode. Same names as apps.web.urls."""

from __future__ import annotations

from django.urls import path
from django.views.generic import RedirectView

from apps.web import views

app_name = "web"

urlpatterns = [
    path("", RedirectView.as_view(pattern_name="web:rsvp", query_string=True)),
    path("rsvp", views.rsvp, name="rsvp"),
    path("rsvp/", RedirectView.as_view(pattern_name="web:rsvp", query_string=True)),
    path("landing/", RedirectView.as_view(pattern_name="web:rsvp", query_string=True)),
]
