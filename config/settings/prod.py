"""Production settings: secure transport, strict cookies, boot validation."""

from __future__ import annotations

from config.logging import build_logging_config
from config.settings.base import *
from config.settings.base import RSVP_ONLY, STATIC_ROOT, env
from config.settings.validation import assert_production_ready

ENVIRONMENT = "prod"
DEBUG = False
LOG_LEVEL = env.str("LOG_LEVEL", default="INFO")
LOGGING = build_logging_config(LOG_LEVEL, json_output=True)

# --- Transport / cookie security ------------------------------------------
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31_536_000, minimum=0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = env.bool("SECURE_HSTS_PRELOAD", default=False)
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SESSION_COOKIE_AGE = env.int("SESSION_COOKIE_AGE", default=60 * 60 * 8, minimum=300)
SESSION_SAVE_EVERY_REQUEST = True  # sliding expiry

# --- Storage ---------------------------------------------------------------
STORAGES["staticfiles"] = {
    "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
}
if RSVP_ONLY and not (STATIC_ROOT / "staticfiles.json").exists():
    # RSVP-only must run even where collectstatic never ran (e.g. a bare Vercel
    # deploy): serve the files straight from the app folders instead.
    STORAGES["staticfiles"] = {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}
    WHITENOISE_USE_FINDERS = True

# --- Refuse to start on unsafe or incomplete configuration ----------------
# (Skipped in RSVP-only mode, which serves one static page and needs none of it.)
if not RSVP_ONLY:
    assert_production_ready(globals())
