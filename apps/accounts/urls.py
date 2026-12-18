"""Auth routes, mounted at /api/v1/auth/."""

from __future__ import annotations

from django.urls import path

from apps.accounts import views

app_name = "auth"

urlpatterns = [
    path("login", views.login_view, name="login"),
    path("callback", views.callback_view, name="callback"),
    path("logout", views.logout_view, name="logout"),
]
