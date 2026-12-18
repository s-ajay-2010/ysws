from __future__ import annotations

from django.urls import path

from apps.hackatime import views

urlpatterns = [
    path("hackatime/account", views.HackatimeAccountView.as_view(), name="hackatime-account"),
    path(
        "hackatime/disconnect", views.HackatimeDisconnectView.as_view(), name="hackatime-disconnect"
    ),
    path("hackatime/sync", views.HackatimeSyncView.as_view(), name="hackatime-sync"),
]
