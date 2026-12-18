"""Ledger routes, mounted at /api/v1/."""

from __future__ import annotations

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.ledger import views

router = DefaultRouter()
router.register(r"ledger", views.LedgerEntryViewSet, basename="ledger-entry")

urlpatterns = [
    path("", include(router.urls)),
]
