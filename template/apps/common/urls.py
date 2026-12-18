"""URL routes for shared endpoints (mounted under /api/v1/)."""

from __future__ import annotations

from django.urls import path

from apps.common import admin_views, views

app_name = "common"

urlpatterns = [
    path("health", views.health, name="health"),
    path("health/", views.health, name="health-slash"),
    path("admin/users", admin_views.AdminUserListView.as_view(), name="admin-users"),
    path("admin/users/", admin_views.AdminUserListView.as_view(), name="admin-users-slash"),
    path("admin/projects", admin_views.AdminProjectListView.as_view(), name="admin-projects"),
    path(
        "admin/projects/", admin_views.AdminProjectListView.as_view(), name="admin-projects-slash"
    ),
    path("admin/ledger", admin_views.AdminLedgerListView.as_view(), name="admin-ledger"),
    path("admin/ledger/", admin_views.AdminLedgerListView.as_view(), name="admin-ledger-slash"),
    path("admin/summary", admin_views.AdminSummaryView.as_view(), name="admin-summary"),
    path("admin/summary/", admin_views.AdminSummaryView.as_view(), name="admin-summary-slash"),
]
