"""Settings shared by every environment.

Environment variables are read once, here, through :class:`config.env.Env`.
Static flags are frozen into ``ENV_FLAGS`` and mirrored onto flat settings
(``CURRENCY_PER_HOUR`` and friends) for readability in later phases.
"""

from __future__ import annotations

import re
from pathlib import Path

import dj_database_url

from config.env import Env
from config.flags import load_env_flags
from config.logging import build_logging_config
from config.spec import load_spec

BASE_DIR = Path(__file__).resolve().parents[2]

# The program's blueprint (ysws.json): review pipeline, multipliers, events,
# modules. It also seeds env defaults, so it's read before any env value.
YSWS = load_spec(BASE_DIR)

env = Env()

# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------
ENVIRONMENT = "dev"  # each settings module (dev/test/prod) sets its own
RELEASE = env.str("RELEASE", default="dev")

SECRET_KEY = env.str("SECRET_KEY", default="django-insecure-dev-only-not-for-production")
DEBUG = env.bool("DEBUG", default=False)

ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS")
# On Vercel, also trust this deployment's own addresses (preview and production).
for _vercel_var in ("VERCEL_URL", "VERCEL_BRANCH_URL", "VERCEL_PROJECT_PRODUCTION_URL"):
    _vercel_host = env.str(_vercel_var, default=None)
    if _vercel_host and _vercel_host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_vercel_host)
        CSRF_TRUSTED_ORIGINS.append(f"https://{_vercel_host}")
CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS")
CORS_ALLOW_CREDENTIALS = True

APPEND_SLASH = False
USE_TZ = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "en-us"

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third party
    "corsheaders",
    "rest_framework",
    "drf_spectacular",
    "waffle",
    # Local
    "apps.common",
    "apps.web",
    "apps.accounts",
    "apps.audit",
    "apps.hackatime",
    "apps.projects",
    "apps.reviews",
    "apps.ledger",
    "apps.shop",
    "apps.integrations",
    "apps.program",
    "apps.reviewing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "apps.common.middleware.RequestIdMiddleware",
    "apps.common.middleware.BuiltWithMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "apps.program.middleware.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.DeactivatedUserMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "csp.middleware.CSPMiddleware",
    "apps.common.middleware.MaintenanceModeMiddleware",
    "apps.common.middleware.SiteDisabledMiddleware",
]


# Written by the YSWS Builder when it generated this backend (see README).
# Sent as X-Built-With and served at /.well-known/ysws-builder.json.
def _builder_marker() -> dict | None:
    import json as _json

    try:
        data = _json.loads((BASE_DIR / "ysws-builder.json").read_text())
    except (OSError, ValueError):
        return None
    build = str(data.get("build", "")) if isinstance(data, dict) else ""
    if not re.fullmatch(r"[0-9a-f]{1,32}", build):
        return None
    return {
        "built_with": "YSWS Builder",
        "builder": str(data.get("builder", ""))[:200],
        "build": build,
    }


BUILT_WITH = _builder_marker()

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.common.context_processors.program",
            ],
        },
    },
]

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
DATABASES = {
    "default": dj_database_url.parse(
        env.str("DATABASE_URL", default="postgresql://ysws:ysws@localhost:5432/ysws"),
        conn_max_age=env.int("DB_CONN_MAX_AGE", default=60, minimum=0),
        conn_health_checks=True,
    )
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ---------------------------------------------------------------------------
# Cache and sessions (never per-process memory outside tests)
# ---------------------------------------------------------------------------
REDIS_URL = env.str("REDIS_URL", default=None)
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": "ysws",
        }
    }
else:
    # Database cache: shared between web and worker, unlike LocMemCache.
    # The table is created by ``manage.py createcachetable`` in the migrate step.
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.db.DatabaseCache",
            "LOCATION": "django_cache",
            "KEY_PREFIX": "ysws",
        }
    }

SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = env.bool("SESSION_COOKIE_SECURE", default=False)
# The pages' scripts read the token from a <meta> tag, never the cookie.
CSRF_COOKIE_HTTPONLY = env.bool("CSRF_COOKIE_HTTPONLY", default=True)
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = env.bool("CSRF_COOKIE_SECURE", default=False)

# ---------------------------------------------------------------------------
# Static and media
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# The built React app (frontend/, `npm run build`) is served from /static/app/;
# its index.html is answered for every /app/ route by apps.web.api.spa.
_SPA_DIST = BASE_DIR / "frontend" / "dist"
STATICFILES_DIRS = [("app", _SPA_DIST)] if _SPA_DIST.is_dir() else []
# The starter participant site the YSWS Builder generates (site/), served at
# /app/ with its files under /static/site/.
_SITE_DIR = BASE_DIR / "site"
if _SITE_DIR.is_dir():
    STATICFILES_DIRS.append(("site", _SITE_DIR))
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env.str("MEDIA_ROOT", default=str(BASE_DIR / "media")))

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    # Development and tests serve unhashed files directly. Production selects the
    # manifest storage in config.settings.prod after collectstatic has run.
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
S3_BUCKET_NAME = env.str("S3_BUCKET_NAME", default=None)
if S3_BUCKET_NAME:
    STORAGES["default"] = {"BACKEND": "storages.backends.s3.S3Storage"}
    AWS_STORAGE_BUCKET_NAME = S3_BUCKET_NAME
    AWS_S3_ENDPOINT_URL = env.str("S3_ENDPOINT_URL", default=None)
    AWS_S3_REGION_NAME = env.str("S3_REGION_NAME", default=None)
    AWS_ACCESS_KEY_ID = env.str("S3_ACCESS_KEY_ID", default=None)
    AWS_SECRET_ACCESS_KEY = env.str("S3_SECRET_ACCESS_KEY", default=None)
    AWS_DEFAULT_ACL = None
    AWS_QUERYSTRING_AUTH = True

# Upload policy (enforced again at magic-byte validation time, phase 4).
MAX_UPLOAD_BYTES = env.int("MAX_UPLOAD_BYTES", default=5 * 1024 * 1024, minimum=1024)

# ---------------------------------------------------------------------------
# Security headers
# ---------------------------------------------------------------------------
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"

# Profile pictures come from Cachet, a cache of Slack profile pictures:
# <CACHET_BASE_URL>/users/<slack id>/r redirects to the picture. Blank turns
# profile pictures off (everyone gets the plain avatar circle).
CACHET_BASE_URL = (env.str("CACHET_BASE_URL", default="https://cachet.dunkirk.sh") or "").rstrip(
    "/"
)
# Images may come from Cachet and the hosts it redirects to (Slack's avatar
# hosts, and Cachet's default-avatar bucket); a browser checks every redirect hop.
_AVATAR_IMG_SOURCES = (
    (
        CACHET_BASE_URL,
        "https://avatars.slack-edge.com",
        "https://a.slack-edge.com",
        "https://secure.gravatar.com",
        "https://l4-bucket.dunkirk.sh",
    )
    if CACHET_BASE_URL
    else ()
)

# django-csp 4.x policy. Frames are denied outright, scripts are same-origin
# only, and there is no inline script allowance anywhere.
CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": ("'self'",),
        "script-src": ("'self'",),
        "style-src": ("'self'", "'unsafe-inline'"),
        "img-src": ("'self'", "data:", *_AVATAR_IMG_SOURCES),
        "font-src": ("'self'",),
        "connect-src": ("'self'",),
        "frame-ancestors": ("'none'",),
        "base-uri": ("'self'",),
        "form-action": ("'self'",),
        "object-src": ("'none'",),
    },
    "EXCLUDE_URL_PREFIXES": [],
}

TRUST_CLOUDFLARE_IP = env.bool("TRUST_CLOUDFLARE_IP", default=False)
if TRUST_CLOUDFLARE_IP:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = True

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_LEVEL = env.str("LOG_LEVEL", default="INFO")
LOGGING = build_logging_config(LOG_LEVEL, json_output=not DEBUG)

# ---------------------------------------------------------------------------
# Auth (Hack Club Auth OAuth2/OIDC) - consumed in phase 2
# ---------------------------------------------------------------------------
HACKCLUB_ISSUER = env.str("HACKCLUB_ISSUER", default="https://auth.hackclub.com")
HACKCLUB_CLIENT_ID = env.str("HACKCLUB_CLIENT_ID", default=None)
HACKCLUB_CLIENT_SECRET = env.str("HACKCLUB_CLIENT_SECRET", default=None)
HACKCLUB_REDIRECT_URI = env.str("HACKCLUB_REDIRECT_URI", default=None)
HACKCLUB_SCOPES = env.list(
    "HACKCLUB_SCOPES",
    default=[
        "openid",
        "profile",
        "email",
        "name",
        "slack_id",
        "verification_status",
        # Mailing address for shipping prizes; requires HQ scope approval.
        "address",
    ],
)
AUTH_LOGIN_URL = env.str("AUTH_LOGIN_URL", default="/api/v1/auth/login")
LOGIN_URL = AUTH_LOGIN_URL
AUTH_POST_LOGIN_REDIRECT = env.str("AUTH_POST_LOGIN_REDIRECT", default="/home")

# Organizer setup console (/app/setup, apps.program). Until an admin exists,
# the console opens with this code, or one made by `manage.py setup_code`.
SETUP_CODE = env.str("SETUP_CODE", default=None)
# How long each process may reuse the setup row before reading it again.
PROGRAM_CONFIG_TTL_SECONDS = env.float("PROGRAM_CONFIG_TTL_SECONDS", default=5.0, minimum=0.0)
# How long a sign-in may stay in flight before its state is refused.
AUTH_STATE_TTL_SECONDS = env.int("AUTH_STATE_TTL_SECONDS", default=600, minimum=60)
AUTH_USER_MODEL = "accounts.User"
# Hack Club Auth is the only way in: the backend rejects every credential check,
# so a local password (from a management command, an old row or a former admin
# flow) can never open a session. Only the OIDC callback calls login().
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.HackClubAuthBackend"]
# The password-writing paths Django still ships (``manage.py changepassword``,
# ``createsuperuser``'s prompt, the unused ``SetPasswordForm``) all call
# ``validate_password`` before saving. This refuses every password, so they abort
# with the reason instead of storing a hash that cannot open a session.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "apps.accounts.passwords.NoLocalPasswords", "OPTIONS": {}},
]

# OIDC transport. The issuer's discovery document supplies the endpoints unless
# all three explicit endpoints are set (tests, or a pinned deployment).
HACKCLUB_TIMEOUT_SECONDS = env.float("HACKCLUB_TIMEOUT_SECONDS", default=8.0, minimum=1.0)
HACKCLUB_DISCOVERY_TTL_SECONDS = env.int("HACKCLUB_DISCOVERY_TTL_SECONDS", default=3600, minimum=60)
HACKCLUB_JWKS_TTL_SECONDS = env.int("HACKCLUB_JWKS_TTL_SECONDS", default=300, minimum=30)
HACKCLUB_CLOCK_SKEW_SECONDS = env.int("HACKCLUB_CLOCK_SKEW_SECONDS", default=60, minimum=0)
HACKCLUB_AUTHORIZATION_ENDPOINT = env.str("HACKCLUB_AUTHORIZATION_ENDPOINT", default=None)
HACKCLUB_TOKEN_ENDPOINT = env.str("HACKCLUB_TOKEN_ENDPOINT", default=None)
HACKCLUB_JWKS_URI = env.str("HACKCLUB_JWKS_URI", default=None)
HACKCLUB_TOKEN_AUTH_METHOD = env.choice(
    "HACKCLUB_TOKEN_AUTH_METHOD",
    choices=("client_secret_post", "client_secret_basic"),
    default="client_secret_post",
)
# Verification statuses that make an account eligible to ship projects.
HACKCLUB_ELIGIBLE_STATUSES = env.list("HACKCLUB_ELIGIBLE_STATUSES", default=["verified"])

# Hackatime - consumed in phase 3
HACKATIME_API_BASE = env.str("HACKATIME_API_BASE", default="https://hackatime.hackclub.com")
HACKATIME_CLIENT_ID = env.str("HACKATIME_CLIENT_ID", default=None)
HACKATIME_CLIENT_SECRET = env.str("HACKATIME_CLIENT_SECRET", default=None)
HACKATIME_REDIRECT_URI = env.str("HACKATIME_REDIRECT_URI", default=None)
HACKATIME_TIMEOUT_SECONDS = env.float("HACKATIME_TIMEOUT_SECONDS", default=8.0, minimum=1.0)
# Only Hackatime time logged on or after this date counts (project list, hours,
# project check). Unset: all time counts.
HACKATIME_START_DATE = env.date("HACKATIME_START_DATE")

# GitHub - consumed in phase 3. Only the REST API is ever called.
GITHUB_API_BASE = env.str("GITHUB_API_BASE", default="https://api.github.com")
GITHUB_TIMEOUT_SECONDS = env.float("GITHUB_TIMEOUT_SECONDS", default=8.0, minimum=1.0)

# Encryption at rest (MultiFernet; first key encrypts, all keys decrypt)
FIELD_ENCRYPTION_KEYS = env.list("FIELD_ENCRYPTION_KEYS")

# External integrations
AIRTABLE_API_KEY = env.str("AIRTABLE_API_KEY", default=None)
AIRTABLE_BASE_ID = env.str("AIRTABLE_BASE_ID", default=None)
SLACK_SIGNING_SECRET = env.str("SLACK_SIGNING_SECRET", default=None)
# Ari, the external review platform - consumed in phase 4.
ARI_API_BASE = env.str("ARI_API_BASE", default="https://webhooks.ari.hackclub.com")
# Hack Club NDA service (GET {base}/api/v1/nda_status/<slack id or email>).
# Needed when ysws.json has reviews.require_nda.
NDA_API_BASE = env.str("NDA_API_BASE", default=None)
if NDA_API_BASE:  # accept the endpoint's own URL (…/api/v1/nda_status) too
    NDA_API_BASE = NDA_API_BASE.rstrip("/").removesuffix("/api/v1/nda_status").rstrip("/")
NDA_TIMEOUT_SECONDS = env.float("NDA_TIMEOUT_SECONDS", default=5.0, minimum=1.0)
# How long a lookup is reused: signatures don't expire mid-session, but a new
# signature should count quickly.
NDA_SIGNED_CACHE_SECONDS = env.int("NDA_SIGNED_CACHE_SECONDS", default=3600, minimum=0)
NDA_UNSIGNED_CACHE_SECONDS = env.int("NDA_UNSIGNED_CACHE_SECONDS", default=60, minimum=0)
if YSWS.own_reviews and YSWS.reviews.require_nda and not NDA_API_BASE:
    env.errors.append("NDA_API_BASE: required because ysws.json has reviews.require_nda")
ARI_PROGRAM_ID = env.str("ARI_PROGRAM_ID", default=None)
# Signs our submissions to Ari.
ARI_SIGNING_SECRET = env.str("ARI_SIGNING_SECRET", default=None)
# Verifies Ari's decision webhooks. A separate secret from the signing one.
ARI_WEBHOOK_SECRET = env.str("ARI_WEBHOOK_SECRET", default=None)
ARI_TIMEOUT_SECONDS = env.float("ARI_TIMEOUT_SECONDS", default=15.0, minimum=1.0)
ARI_WEBHOOK_TOLERANCE_SECONDS = env.int("ARI_WEBHOOK_TOLERANCE_SECONDS", default=300, minimum=30)


# ---------------------------------------------------------------------------
# Static flags (boot time) and their flat aliases
# ---------------------------------------------------------------------------
ENV_FLAGS = load_env_flags(env)

MAINTENANCE_MODE = ENV_FLAGS.maintenance_mode
SITE_DISABLED = ENV_FLAGS.site_disabled
MAINTENANCE_EXEMPT_PATHS = [
    "/django-admin/",
    "/api/v1/health",
    "/api/v1/webhooks/",
    "/api/v1/slack/",
    "/api/v1/auth/",
]
REVIEW_BACKEND = ENV_FLAGS.review_backend
ALLOW_SIGNUPS = ENV_FLAGS.allow_signups
REQUIRE_VERIFICATION = ENV_FLAGS.require_verification
ENABLE_SHOP = ENV_FLAGS.enable_shop
AIRTABLE_SYNC_ENABLED = ENV_FLAGS.airtable_sync_enabled

PROGRAM = ENV_FLAGS.program

# Project rules (apps/projects/checks.py)
LANG_REQUIRED = ENV_FLAGS.lang_required
LANG_MIN_RATIO = ENV_FLAGS.lang_min_ratio
LANG_CAPPED = ENV_FLAGS.lang_capped
LANG_CAPPED_MAX_RATIO = ENV_FLAGS.lang_capped_max_ratio
SOURCE_EXTENSIONS = ENV_FLAGS.source_extensions
MIN_SOURCE_FILES = ENV_FLAGS.min_source_files
MIN_SHIP_HOURS = ENV_FLAGS.min_ship_hours
IGNORE_LANGS = ENV_FLAGS.ignore_langs
PROJECT_CHECKS = ENV_FLAGS.project_checks
CURRENCY_PER_HOUR = ENV_FLAGS.currency_per_hour
MAX_HOURS_PER_PROJECT = ENV_FLAGS.max_hours_per_project
GITHUB_TOKEN = ENV_FLAGS.github_token

# Waffle (runtime flags) defaults; real rows are synced by ``manage.py sync_flags``.
WAFFLE_FLAG_DEFAULT = False
WAFFLE_CACHE_PREFIX = "waffle"

# Shared-cache rate limits: (requests, window in seconds).
# Kept in code rather than the environment so a limit cannot be silently
# switched off by a stray deployment variable.
RATE_LIMITS: dict[str, tuple[int, int]] = {
    "auth_login": (20, 3600),
    "auth_callback": (60, 3600),
    "auth_logout": (60, 3600),
    "me_write": (60, 3600),
    "user_list": (120, 3600),
    "hackatime_connect": (20, 3600),
    "hackatime_callback": (60, 3600),
    "hackatime_sync": (60, 3600),
    "project_ship": (30, 3600),
    # Each project check makes GitHub calls with the shared token.
    "project_check": (60, 3600),
    "shop_order": (30, 3600),
    # Guessing a setup code: few tries, long window.
    "setup_unlock": (10, 3600),
    "setup_write": (300, 3600),
    "api_default": (600, 3600),
}

# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_THROTTLE_CLASSES": ["apps.common.ratelimit.DefaultApiThrottle"],
    "DEFAULT_PAGINATION_CLASS": "apps.common.pagination.DefaultCursorPagination",
    "PAGE_SIZE": env.int("API_PAGE_SIZE", default=25, minimum=1),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "rest_framework.views.exception_handler",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

SPECTACULAR_SETTINGS = {
    "TITLE": f"{ENV_FLAGS.program.name} API",
    "DESCRIPTION": (
        f"{ENV_FLAGS.program.name}: a You Ship, We Ship program. "
        f"Currency: {ENV_FLAGS.program.currency_name} ({ENV_FLAGS.program.currency_symbol})."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    # The API reference is for signed-in users, not the open internet.
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAuthenticated"],
    "COMPONENT_SPLIT_REQUEST": True,
}

# ---------------------------------------------------------------------------
# RSVP-only mode
# ---------------------------------------------------------------------------
# RSVP_ONLY=true serves just the RSVP page (/rsvp; / redirects there) and
# /healthz, and boots without any other configuration: nothing else is routed,
# nothing touches a database, and the production checks are skipped. Any
# setting that is provided (SECRET_KEY, DJANGO_ALLOWED_HOSTS, RSVP_URL, ...) is
# still used.
RSVP_ONLY = env.bool("RSVP_ONLY", default=False)
# Where the RSVP buttons go (the external RSVP form).
RSVP_URL = env.str("RSVP_URL", default="")
if RSVP_ONLY:
    import secrets as _secrets

    ROOT_URLCONF = "config.urls_rsvp"
    if not env.str("SECRET_KEY"):
        # Nothing is signed that must outlive the process, so a throwaway key is fine.
        SECRET_KEY = _secrets.token_urlsafe(50)
    if not env.list("DJANGO_ALLOWED_HOSTS"):
        ALLOWED_HOSTS = ["*"]
    if not env.str("DATABASE_URL"):
        # Never queried; an empty in-memory database keeps Django happy.
        DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
    if not REDIS_URL:
        CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
    # Only middleware that needs no database or sign-in: no sessions, auth,
    # messages, maintenance flags or audit history.
    MIDDLEWARE = [
        "django.middleware.security.SecurityMiddleware",
        "whitenoise.middleware.WhiteNoiseMiddleware",
        "apps.common.middleware.RequestIdMiddleware",
        "django.middleware.common.CommonMiddleware",
        "django.middleware.clickjacking.XFrameOptionsMiddleware",
        "csp.middleware.CSPMiddleware",
    ]
    # The admin app stays installed (models import it) but isn't routed, so its
    # checks for the session/auth/messages middleware removed above don't apply.
    # Without this, `runserver` and `manage.py check` refuse to start.
    SILENCED_SYSTEM_CHECKS = ["admin.E408", "admin.E409", "admin.E410"]

# ---------------------------------------------------------------------------
# Fail fast: every environment problem at once
# ---------------------------------------------------------------------------
# In RSVP-only mode the other variables don't matter, so their problems don't
# stop the boot (an unparsable RSVP_ONLY itself means normal mode, which does).
if not RSVP_ONLY:
    env.fail_if_errors("environment")
