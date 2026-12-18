"""Production boot guard: one error listing every unsafe setting."""

from __future__ import annotations

from config.settings.validation import production_config_errors

GOOD_ENV = {
    "SECRET_KEY": "x" * 64,
    "DATABASE_URL": "postgresql://u:p@db:5432/ysws",
    "DJANGO_ALLOWED_HOSTS": "ysws.example.com",
    "DJANGO_CSRF_TRUSTED_ORIGINS": "https://ysws.example.com",
    "FIELD_ENCRYPTION_KEYS": "key-one",
}

GOOD_CONFIG = {
    "SECRET_KEY": "x" * 64,
    "DEBUG": False,
    "ALLOWED_HOSTS": ["ysws.example.com"],
    "CSRF_TRUSTED_ORIGINS": ["https://ysws.example.com"],
    "SESSION_COOKIE_SECURE": True,
    "CSRF_COOKIE_SECURE": True,
    "SECURE_SSL_REDIRECT": True,
    "SECURE_HSTS_SECONDS": 31_536_000,
    "CACHES": {
        "default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache"},
    },
}


def test_safe_production_config_has_no_errors():
    assert production_config_errors(GOOD_CONFIG, GOOD_ENV) == []


def test_every_missing_variable_is_reported_at_once():
    errors = production_config_errors(GOOD_CONFIG, {})
    for name in GOOD_ENV:
        assert any(error.startswith(f"{name}:") for error in errors), name


def test_sign_in_credentials_may_come_from_setup_instead_of_env():
    # Organizers can enter Hack Club Auth credentials in /app/setup.
    assert production_config_errors(GOOD_CONFIG, GOOD_ENV) == []
    assert not any(e.startswith("HACKCLUB_") for e in production_config_errors(GOOD_CONFIG, {}))


def test_debug_must_be_off():
    errors = production_config_errors({**GOOD_CONFIG, "DEBUG": True}, GOOD_ENV)
    assert any(error.startswith("DEBUG:") for error in errors)


def test_default_secret_key_is_refused():
    errors = production_config_errors(
        {**GOOD_CONFIG, "SECRET_KEY": "django-insecure-dev-only-not-for-production"},
        GOOD_ENV,
    )
    assert any(error.startswith("SECRET_KEY:") for error in errors)


def test_wildcard_host_and_loopback_are_refused():
    errors = production_config_errors({**GOOD_CONFIG, "ALLOWED_HOSTS": ["*"]}, GOOD_ENV)
    assert any("wildcard" in error for error in errors)

    errors = production_config_errors({**GOOD_CONFIG, "ALLOWED_HOSTS": ["localhost"]}, GOOD_ENV)
    assert any("loopback" in error for error in errors)


def test_http_csrf_origin_is_refused_when_ssl_redirect_is_on():
    errors = production_config_errors(
        {**GOOD_CONFIG, "CSRF_TRUSTED_ORIGINS": ["http://ysws.example.com"]}, GOOD_ENV
    )
    assert any("must use https://" in error for error in errors)


def test_per_process_cache_is_refused():
    errors = production_config_errors(
        {
            **GOOD_CONFIG,
            "CACHES": {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
        },
        GOOD_ENV,
    )
    assert any("CACHES:" in error for error in errors)
