"""Production boot validation.

The goal is a single, complete error listing everything wrong with the
deployment, raised at import time so the app refuses to start.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from django.core.exceptions import ImproperlyConfigured

REQUIRED_IN_PROD: tuple[str, ...] = (
    "SECRET_KEY",
    "DATABASE_URL",
    "DJANGO_ALLOWED_HOSTS",
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "FIELD_ENCRYPTION_KEYS",
    # Hack Club Auth, Hackatime and Ari credentials are optional here: organizers
    # can enter them in the setup console (apps.program) instead.
)

INSECURE_SECRET_KEYS = frozenset(
    {
        "changeme",
        "secret",
        "django-insecure",
        # The placeholder in .env.example, in case it is copied verbatim.
        "replace-me-with-a-long-random-string-at-least-50-chars",
    }
)


def production_config_errors(
    config: Mapping[str, Any], environ: Mapping[str, str] | None = None
) -> list[str]:
    """Return every production configuration problem, not just the first."""
    environ = environ if environ is not None else os.environ
    errors: list[str] = []

    for name in REQUIRED_IN_PROD:
        value = environ.get(name)
        if value is None or not value.strip():
            errors.append(f"{name}: is required in production but was not set")

    secret_key = str(config.get("SECRET_KEY") or "")
    if (
        not secret_key
        or secret_key in INSECURE_SECRET_KEYS
        or secret_key.startswith("django-insecure-")
        or secret_key.startswith("replace-me")
    ):
        errors.append("SECRET_KEY: refusing to boot with a development or placeholder key")
    elif len(secret_key) < 50:
        errors.append("SECRET_KEY: must be at least 50 characters in production")

    if config.get("DEBUG"):
        errors.append("DEBUG: must be false in production")

    allowed_hosts = list(config.get("ALLOWED_HOSTS") or [])
    if not allowed_hosts:
        errors.append("DJANGO_ALLOWED_HOSTS: must list at least one host")
    elif "*" in allowed_hosts:
        errors.append('DJANGO_ALLOWED_HOSTS: wildcard "*" is not allowed in production')
    elif "localhost" in allowed_hosts or "127.0.0.1" in allowed_hosts:
        errors.append("DJANGO_ALLOWED_HOSTS: must not contain loopback hosts in production")

    csrf_origins = list(config.get("CSRF_TRUSTED_ORIGINS") or [])
    if not csrf_origins:
        errors.append("DJANGO_CSRF_TRUSTED_ORIGINS: must list at least one origin")
    elif config.get("SECURE_SSL_REDIRECT"):
        for origin in csrf_origins:
            if not origin.startswith("https://"):
                errors.append(
                    f"DJANGO_CSRF_TRUSTED_ORIGINS: {origin!r} must use https:// "
                    "while SECURE_SSL_REDIRECT is enabled"
                )

    # Credentialed CORS: every allowed origin can read signed-in responses.
    for origin in list(config.get("CORS_ALLOWED_ORIGINS") or []):
        if not origin.startswith("https://"):
            errors.append(f"CORS_ALLOWED_ORIGINS: {origin!r} must use https:// in production")

    if not config.get("SESSION_COOKIE_SECURE"):
        errors.append("SESSION_COOKIE_SECURE: must be true in production")
    if not config.get("CSRF_COOKIE_SECURE"):
        errors.append("CSRF_COOKIE_SECURE: must be true in production")
    if not config.get("SECURE_SSL_REDIRECT"):
        errors.append("SECURE_SSL_REDIRECT: must be true in production")
    if not config.get("SECURE_HSTS_SECONDS"):
        errors.append("SECURE_HSTS_SECONDS: must be greater than zero in production")

    if config.get("REVIEW_BACKEND") == "external":
        for name in ("ARI_PROGRAM_ID", "ARI_SIGNING_SECRET", "ARI_WEBHOOK_SECRET"):
            if not (environ.get(name) or "").strip():
                errors.append(f"{name}: is required when REVIEW_BACKEND=external")

    caches = config.get("CACHES") or {}
    backend = str((caches.get("default") or {}).get("BACKEND", ""))
    if "LocMemCache" in backend or "DummyCache" in backend:
        errors.append("CACHES: per-process memory cache is not allowed in production")

    return errors


def assert_production_ready(
    config: Mapping[str, Any], environ: Mapping[str, str] | None = None
) -> None:
    errors = production_config_errors(config, environ)
    if errors:
        listing = "\n".join(f"  - {error}" for error in errors)
        raise ImproperlyConfigured(f"Refusing to start in production:\n{listing}")
