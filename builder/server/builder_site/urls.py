from django.urls import path, re_path

from forge import views

urlpatterns = [
    path("api/config", views.config_view),
    path("api/validate", views.validate_view),
    path("api/download", views.download_view),
    path("api/github/login", views.github_login),
    path("api/github/callback", views.github_callback),
    path("api/github/me", views.github_me),
    path("api/github/logout", views.github_logout),
    path("api/github/create", views.github_create),
    path("healthz", views.healthz),
    re_path(r"^(?!api/|static/)(?P<path>.*)$", views.app_view),
]
