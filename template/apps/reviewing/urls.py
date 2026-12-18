from __future__ import annotations

from django.urls import path

from apps.reviewing import views

app_name = "reviewing"

urlpatterns = [
    path("review/config", views.config_view, name="config"),
    path("review/queue", views.queue_view, name="queue"),
    path("review/passes/<int:pk>", views.pass_view, name="pass"),
    path("review/passes/<int:pk>/claim", views.claim_view, name="claim"),
    path("review/passes/<int:pk>/release", views.release_view, name="release"),
    path("review/passes/<int:pk>/decide", views.decide_view, name="decide"),
    path("review/passes/<int:pk>/draft", views.draft_view, name="draft"),
]
