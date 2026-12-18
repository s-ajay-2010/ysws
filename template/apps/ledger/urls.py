"""Ledger routes, mounted at /api/v1/."""

from __future__ import annotations

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.ledger import events, views

router = DefaultRouter()
router.register(r"ledger", views.LedgerEntryViewSet, basename="ledger-entry")

urlpatterns = [
    path("", include(router.urls)),
    path("payouts", events.payouts_view, name="payouts"),
    path("admin/payout-events", events.events_view, name="payout-events"),
    path("admin/payout-events/<int:pk>", events.event_view, name="payout-event"),
]
