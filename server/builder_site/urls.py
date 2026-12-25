from django.urls import path, re_path

from forge import views

urlpatterns = [
    path("api/config", views.config_view),
    path("api/auth/login", views.auth_login),
    path("api/auth/callback", views.auth_callback),
    path("api/auth/dev-login", views.auth_dev_login),
    path("api/auth/logout", views.auth_logout),
    path("api/generations", views.generations_view),
    path("api/draft", views.draft_view),
    path("api/review-platform/analyze", views.analyze_platform_view),
    path("api/starter-preview", views.starter_preview_view),
    path("api/generations/<int:pk>", views.generation_view),
    path("api/validate", views.validate_view),
    path("api/download", views.download_view),
    path("api/github/login", views.github_login),
    path("api/github/callback", views.github_callback),
    path("api/github/me", views.github_me),
    path("api/github/logout", views.github_logout),
    path("api/github/create", views.github_create),
    path("api/admin/accounts", views.admin_accounts_view),
    path("api/admin/accounts/<int:pk>", views.admin_account_view),
    path("api/admin/accounts/<int:pk>/ban", views.admin_ban_view),
    path("api/admin/generations/<int:pk>", views.admin_generation_view),
    path("api/admin/builds/<str:build_id>", views.admin_build_view),
    path("healthz", views.healthz),
    re_path(r"^(?!api/|static/)(?P<path>.*)$", views.app_view),
]
