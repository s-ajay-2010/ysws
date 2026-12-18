"""Review routes, mounted at /api/v1/."""

from __future__ import annotations

from django.urls import path

from apps.reviews import views

urlpatterns = [
    path("webhooks/ari", views.ari_webhook, name="ari-webhook"),
]
