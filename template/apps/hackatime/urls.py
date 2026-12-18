from __future__ import annotations

from django.urls import path

from apps.hackatime import views

app_name = "hackatime"

urlpatterns = [
    path("connect", views.connect_view, name="connect"),
    path("callback", views.callback_view, name="callback"),
]
