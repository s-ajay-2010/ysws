"""YSWS Builder settings. Everything comes from the environment (see .env.example)."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]  # server/
BUILDER_DIR = BASE_DIR.parent  # the repo root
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
# On Vercel, trust the deployment's own hosts without listing them by hand.
for _name in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
    _host = os.environ.get(_name, "").strip()
    if _host and _host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_host)
        CSRF_TRUSTED_ORIGINS.append(f"https://{_host}")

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


def _postgres(url: str) -> dict:
    """Postgres from a URL, ready for a pooler such as Supabase's Supavisor.

    Serverless functions connect through the transaction-mode pooler (port
    6543): no persistent connections, no server-side cursors and no
    server-side prepared statements (psycopg would prepare repeated queries).
    Only known connection options are kept: integrations append extras (e.g.
    ``supa=base-pooler.x``) that psycopg would reject.
    """
    import dj_database_url

    clean = url
    if "?" in url:
        from urllib.parse import parse_qsl, urlencode

        base, query = url.split("?", 1)
        keep = {"sslmode", "sslrootcert", "connect_timeout", "options"}
        clean = base + (
            "?" + q if (q := urlencode([(k, v) for k, v in parse_qsl(query) if k in keep])) else ""
        )
    config = dj_database_url.parse(clean, conn_max_age=0, conn_health_checks=False)
    config["ENGINE"] = "django.db.backends.postgresql"
    config["DISABLE_SERVER_SIDE_CURSORS"] = True
    config.setdefault("OPTIONS", {})
    config["OPTIONS"]["prepare_threshold"] = None
    config["OPTIONS"].setdefault("sslmode", "require" if not DEBUG else "prefer")
    return config


# DATABASE_URL, or POSTGRES_URL as the Supabase Vercel integration names it.
_database_url = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL") or ""
DATABASES = {
    "default": _postgres(_database_url)
    if _database_url
    else {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": os.environ.get("BUILDER_DB_PATH") or BASE_DIR / "builder.sqlite3",
    }
}
if not DEBUG and not _database_url:
    raise RuntimeError("Set DATABASE_URL (Supabase transaction pooler, port 6543)")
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
# The built site (web/dist) is served from the root, like Vercel's CDN does.
WHITENOISE_ROOT = WEB_DIST if WEB_DIST.exists() else None

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# GitHub OAuth app (github.com/settings/developers). Callback:
#   <BUILDER_PUBLIC_URL>/api/github/callback
GITHUB_CLIENT_ID = os.environ.get("GITHUB_CLIENT_ID", "")
GITHUB_CLIENT_SECRET = os.environ.get("GITHUB_CLIENT_SECRET", "")
GITHUB_API = os.environ.get("GITHUB_API", "https://api.github.com").rstrip("/")
GITHUB_WEB = os.environ.get("GITHUB_WEB", "https://github.com").rstrip("/")
BUILDER_PUBLIC_URL = os.environ.get("BUILDER_PUBLIC_URL", "").rstrip("/") or (
    f"https://{os.environ['VERCEL_PROJECT_PRODUCTION_URL']}"
    if os.environ.get("VERCEL_ENV") == "production"
    and os.environ.get("VERCEL_PROJECT_PRODUCTION_URL")
    else ""
)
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
# Accept the endpoint's own URL too (…/api/v1/nda_status): keep only the base.
NDA_API_BASE = NDA_API_BASE.removesuffix("/api/v1/nda_status").rstrip("/")
BUILDER_REQUIRE_NDA = _bool("BUILDER_REQUIRE_NDA", True)

# Builder admins: Hack Club Auth subject ids (the `sub` claim), comma separated.
# They can see every account and what it built, and ban or unban accounts.
# Keyed on the subject, never on email or Slack ID, which aren't proven.
BUILDER_ADMINS = frozenset(_list("BUILDER_ADMINS"))
NDA_SIGN_URL = os.environ.get("NDA_SIGN_URL", "")

# Missing sign-in or NDA settings don't stop the boot: the site stays shut
# (no sign-in; or the NDA check fails closed) until they're set.
# Profile pictures: <CACHET_BASE_URL>/users/<slack id>/r redirects to Slack's.
CACHET_BASE_URL = os.environ.get("CACHET_BASE_URL", "https://cachet.dunkirk.sh").rstrip("/")

# Reading another review platform's docs: any OpenAI-compatible chat endpoint,
# with the builder owner's own key. Default: NVIDIA's free Kimi K3.1 Pro
# endpoint (build.nvidia.com). Without LLM_API_KEY the analyzer is off.
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "https://integrate.api.nvidia.com/v1")
LLM_API_KEY = os.environ.get("LLM_API_KEY") or os.environ.get("NVIDIA_API_KEY", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "moonshotai/kimi-k3.1-pro")
LLM_REASONING_EFFORT = os.environ.get("LLM_REASONING_EFFORT", "low")
LLM_TIMEOUT_SECONDS = float(os.environ.get("LLM_TIMEOUT_SECONDS", "55"))
PLATFORM_ANALYSES_PER_HOUR = int(os.environ.get("PLATFORM_ANALYSES_PER_HOUR", "10"))

# Where the browser lands after the GitHub round trip (the React app).
BUILDER_APP_URL = os.environ.get("BUILDER_APP_URL", "/").rstrip("/") or "/"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
