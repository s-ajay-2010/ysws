"""Account API routes, mounted at /api/v1/."""

from __future__ import annotations

from django.urls import path

from apps.accounts import views

urlpatterns = [
    path("me", views.MeView.as_view(), name="me"),
    path("me/profile", views.ProfileInfoView.as_view(), name="me-profile"),
    path("profile", views.ProfileInfoView.as_view(), name="profile"),
    path("profile-info", views.ProfileInfoView.as_view(), name="profile-info"),
    path("users/<int:pk>/impersonate", views.ImpersonateView.as_view(), name="user-impersonate"),
    path("impersonate/stop", views.ImpersonateStopView.as_view(), name="impersonate-stop"),
    path(
        "auth/impersonate/stop", views.ImpersonateStopView.as_view(), name="auth-impersonate-stop"
    ),
    path("users", views.UserListView.as_view(), name="user-list"),
    path("users/<int:pk>", views.UserDetailView.as_view(), name="user-detail"),
    path("users/<int:pk>/role", views.RoleChangeView.as_view(), name="user-role"),
    path("users/<int:pk>/ban", views.UserBanView.as_view(), name="user-ban"),
    path("users/<int:pk>/unban", views.UserUnbanView.as_view(), name="user-unban"),
]
