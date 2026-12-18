"""Test settings: fast hashers, isolated database, no network side effects.

Local runs use an in-memory SQLite database unless ``TEST_DATABASE_URL`` (or
``DATABASE_URL``) is provided. CI passes a PostgreSQL URL so
Postgres-specific behaviour (row locks, constraints, triggers) is exercised.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import dj_database_url

from config.settings.base import *
from config.settings.base import env

ENVIRONMENT = "test"
DEBUG = False

_test_database_url = env.str("TEST_DATABASE_URL", default=None) or env.str(
    "DATABASE_URL", default=None
)
if _test_database_url:
    DATABASES = {
        "default": dj_database_url.parse(_test_database_url, conn_max_age=0),
    }
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}

# Test-process only. Dev and production use the database cache (or Redis).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "ysws-tests",
    }
}

# Read the setup row fresh every time so tests never see each other's config.
PROGRAM_CONFIG_TTL_SECONDS = 0

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

MEDIA_ROOT = Path(tempfile.mkdtemp(prefix="ysws-test-media-"))

# Never let a test hit a real integration by accident.
AIRTABLE_SYNC_ENABLED = False
GITHUB_TOKEN = None

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"null": {"class": "logging.NullHandler"}},
    "root": {"handlers": ["null"], "level": "CRITICAL"},
}
