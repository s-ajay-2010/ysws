"""Environment parsing and static flag validation."""

from __future__ import annotations

from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured

from config.env import Env
from config.flags import load_env_flags

# Defaults are read from the base module so test-only mutations (e.g. Django
# adding ``testserver`` to ALLOWED_HOSTS) don't pollute the comparison.
from config.settings import base as base_settings

# Env vars whose example value must keep every entry from the settings default.
# Copying .env.example sets these explicitly, so dropping a default entry there
# silently disables the feature (see HACKCLUB_SCOPES / `address`).
_LIST_ENV_VARS = {
    "DJANGO_ALLOWED_HOSTS": "ALLOWED_HOSTS",
    "DJANGO_CSRF_TRUSTED_ORIGINS": "CSRF_TRUSTED_ORIGINS",
    "CORS_ALLOWED_ORIGINS": "CORS_ALLOWED_ORIGINS",
    "HACKCLUB_SCOPES": "HACKCLUB_SCOPES",
    "HACKCLUB_ELIGIBLE_STATUSES": "HACKCLUB_ELIGIBLE_STATUSES",
    "IGNORE_LANGS": "IGNORE_LANGS",
}


def _parse_env_example() -> dict[str, str]:
    path = Path(__file__).resolve().parents[1] / ".env.example"
    result: dict[str, str] = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if " #" in value:
            value = value.split(" #", 1)[0].strip()
        result[key] = value
    return result


def test_env_example_preserves_settings_list_defaults():
    example = _parse_env_example()
    for env_name, setting_name in _LIST_ENV_VARS.items():
        if env_name not in example or not example[env_name]:
            continue
        default = getattr(base_settings, setting_name)
        if not isinstance(default, (list, tuple)):
            continue
        example_values = {part.strip() for part in example[env_name].split(",") if part.strip()}
        missing = set(default) - example_values
        assert not missing, (
            f"{env_name} in .env.example is missing default entries "
            f"{sorted(missing)!r} from settings.{setting_name}"
        )


def test_missing_values_are_collected_not_raised_one_by_one():
    env = Env({"SECRET_KEY": "  "})
    env.str("SECRET_KEY", required=True)
    env.str("DATABASE_URL", required=True)
    assert len(env.errors) == 2
    assert any("SECRET_KEY" in error for error in env.errors)
    assert any("DATABASE_URL" in error for error in env.errors)

    with pytest.raises(ImproperlyConfigured) as excinfo:
        env.fail_if_errors()
    assert "SECRET_KEY" in str(excinfo.value)
    assert "DATABASE_URL" in str(excinfo.value)


def test_bool_accepts_common_spellings_and_rejects_junk():
    env = Env({"A": "yes", "B": "OFF", "C": "maybe"})
    assert env.bool("A") is True
    assert env.bool("B") is False
    assert env.bool("C", default=False) is False
    assert env.errors == ["C: expected a boolean, got 'maybe'"]


def test_int_respects_bounds():
    env = Env({"CURRENCY_PER_HOUR": "0"})
    assert env.int("CURRENCY_PER_HOUR", default=5, minimum=1) == 5
    assert "CURRENCY_PER_HOUR" in env.errors[0]


def test_flags_defaults_accept_any_project_and_pay_5_per_hour():
    flags = load_env_flags(Env({}))
    assert flags.lang_required == () and flags.lang_min_ratio == 0.0
    assert flags.lang_capped == () and flags.lang_capped_max_ratio == 1.0
    assert flags.min_source_files == 0 and flags.min_ship_hours == 0.0
    assert flags.program.name == "YSWS" and flags.program.currency_symbol == "TK"
    assert flags.currency_per_hour == 5
    assert flags.review_backend == "local"
    assert flags.maintenance_mode is False
    assert "Dockerfile" in flags.ignore_langs
    # A token must never leak through repr/logging.
    token_flags = load_env_flags(Env({"GITHUB_TOKEN": "ghp_secret"}))
    assert "ghp_secret" not in repr(token_flags)


def test_flags_reject_impossible_ratios():
    env = Env(
        {
            "LANG_REQUIRED": "Java",
            "LANG_MIN_RATIO": "0.99",
            "LANG_CAPPED": "Kotlin",
            "LANG_CAPPED_MAX_RATIO": "0.05",
        }
    )
    load_env_flags(env)
    assert any("cannot exceed 1.0" in error for error in env.errors)


def test_flags_reject_unknown_review_backend():
    env = Env({"REVIEW_BACKEND": "carrier-pigeon"})
    flags = load_env_flags(env)
    assert flags.review_backend == "local"
    assert any("REVIEW_BACKEND" in error for error in env.errors)


def test_ignore_langs_is_configurable():
    flags = load_env_flags(Env({"IGNORE_LANGS": "Dockerfile,Shell"}))
    assert flags.ignore_langs == ("Dockerfile", "Shell")
