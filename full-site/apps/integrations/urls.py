from __future__ import annotations

from django.urls import path

from apps.integrations import views

urlpatterns = [
    path("slack/events", views.slack_events, name="slack-events"),
    path("slack/commands", views.slack_interactive, name="slack-commands"),
    path("slack/interactive", views.slack_interactive, name="slack-interactive"),
]
