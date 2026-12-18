"""YSWS Builder settings. Everything comes from the environment (see .env.example)."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]  # builder/server
BUILDER_DIR = BASE_DIR.parent  # builder/
TEMPLATE_DIR = Path(os.environ.get("BUILDER_TEMPLATE_DIR") or BUILDER_DIR / "template")
WEB_DIST = BUILDER_DIR / "web" / "dist"


def _bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    return default if value is None else value.strip().lower() in ("1", "true", "yes", "on")


def _list(name: str) -> list[str]:
    return [v.strip() for v in os.environ.get(name, "").split(",") if v.strip()]


DEBUG = _bool("DEBUG", False)
SECRET_KEY = os.environ.get("BUILDER_SECRET_KEY") or (
    "dev-only-builder-key-not-for-production" if DEBUG else ""
)
if not SECRET_KEY:
    raise RuntimeError("BUILDER_SECRET_KEY must be set when DEBUG is off")

ALLOWED_HOSTS = _list("ALLOWED_HOSTS") or (["localhost", "127.0.0.1"] if DEBUG else [])
CSRF_TRUSTED_ORIGINS = _list("CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "forge",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "builder_site.urls"
WSGI_APPLICATION = "builder_site.wsgi.application"
TEMPLATES: list = []

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("BUILDER_DB_PATH") or BASE_DIR / "builder.sqlite3",
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

SESSION_COOKIE_NAME = "builder_session"
SESSION_COOKIE_AGE = 60 * 60 * 8
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = _bool("SECURE_SSL_REDIRECT", True)
    SECURE_HSTS_SECONDS = 31_536_000

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [WEB_DIST] if WEB_DIST.exists() else []

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# GitHub OAuth app (github.com/settings/developers). Callback:
#   <BUILDER_PUBLIC_URL>/api/github/callback
GITHUB_CLIENT_ID = os.environ.get("GITHUB_CLIENT_ID", "")
GITHUB_CLIENT_SECRET = os.environ.get("GITHUB_CLIENT_SECRET", "")
GITHUB_API = os.environ.get("GITHUB_API", "https://api.github.com").rstrip("/")
GITHUB_WEB = os.environ.get("GITHUB_WEB", "https://github.com").rstrip("/")
BUILDER_PUBLIC_URL = os.environ.get("BUILDER_PUBLIC_URL", "").rstrip("/")
# Sign-in: Hack Club Auth (OpenID Connect). Register the builder as an app with
# the callback <BUILDER_PUBLIC_URL>/api/auth/callback.
HACKCLUB_ISSUER = os.environ.get("HACKCLUB_ISSUER", "https://auth.hackclub.com").rstrip("/")
HACKCLUB_CLIENT_ID = os.environ.get("HACKCLUB_CLIENT_ID", "")
HACKCLUB_CLIENT_SECRET = os.environ.get("HACKCLUB_CLIENT_SECRET", "")
HACKCLUB_SCOPES = _list("HACKCLUB_SCOPES") or ["openid", "profile", "email", "name", "slack_id"]
# Local development only: a "Sign in as a dev organizer" button (needs DEBUG).
BUILDER_DEV_LOGIN = DEBUG and _bool("BUILDER_DEV_LOGIN", True)

# Organizers must have signed the Hack Club NDA. NDA_API_BASE is the NDA
# service (GET {base}/api/v1/nda_status/<slack id or email>); generated
# backends get the same URL for their reviewers' check.
NDA_API_BASE = os.environ.get("NDA_API_BASE", "").rstrip("/")
BUILDER_REQUIRE_NDA = _bool("BUILDER_REQUIRE_NDA", True)
NDA_SIGN_URL = os.environ.get("NDA_SIGN_URL", "")

if not DEBUG:
    _missing = [
        name
        for name, value in (
            ("HACKCLUB_CLIENT_ID", HACKCLUB_CLIENT_ID),
            ("HACKCLUB_CLIENT_SECRET", HACKCLUB_CLIENT_SECRET),
            ("NDA_API_BASE", NDA_API_BASE if BUILDER_REQUIRE_NDA else "set"),
        )
        if not value
    ]
    if _missing:
        raise RuntimeError(f"Set {', '.join(_missing)} (see builder/.env.example)")

# Where the browser lands after the GitHub round trip (the React app).
BUILDER_APP_URL = os.environ.get("BUILDER_APP_URL", "/").rstrip("/") or "/"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
