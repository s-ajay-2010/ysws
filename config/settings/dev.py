"""Local development settings: DEBUG on, relaxed transport security."""

from __future__ import annotations

from config.logging import build_logging_config
from config.settings.base import *
from config.settings.base import REST_FRAMEWORK, env

ENVIRONMENT = "dev"
DEBUG = env.bool("DEBUG", default=True)

ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]", *env.list("DJANGO_ALLOWED_HOSTS")]

# Dev only: allow the Browsable API and plain-http cookies.
REST_FRAMEWORK = {
    **REST_FRAMEWORK,
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ],
}

SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_SSL_REDIRECT = False

EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
INTERNAL_IPS = ["127.0.0.1"]

LOGGING = build_logging_config("DEBUG", json_output=False)
