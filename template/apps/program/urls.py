"""Organizer setup API, mounted at /api/v1/setup."""

from __future__ import annotations

from django.urls import path

from apps.program import views

app_name = "program"

urlpatterns = [
    path("setup", views.SetupView.as_view(), name="setup"),
    path("setup/status", views.status_view, name="setup-status"),
    path("setup/unlock", views.unlock_view, name="setup-unlock"),
    path("setup/env", views.env_view, name="setup-env"),
    path("setup/shop-items", views.ShopItemsView.as_view(), name="setup-shop-items"),
    path(
        "setup/shop-items/<int:pk>",
        views.ShopItemDetailView.as_view(),
        name="setup-shop-item",
    ),
]
