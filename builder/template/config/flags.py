"""Boot-time (static) flags.

These are read once from the environment at process start and then frozen:
changing them requires a restart. Runtime, admin-toggleable behaviour lives in
waffle flags (see ``apps.common.flags``).

This is also where one deployment becomes *a particular* YSWS: its name, its
currency and its project rules are all environment variables, so the same code
runs a Java program, a game jam or a hardware program.

All values are validated together so a bad deployment reports every problem in
a single error.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from config.env import Env

DEFAULT_IGNORE_LANGS: tuple[str, ...] = (
    "Dockerfile",
    "Shell",
    "Makefile",
    "Batchfile",
    "Markdown",
    "Text",
    "JSON",
    "YAML",
)

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


@dataclass(frozen=True, slots=True)
class Program:
    """Who this deployment is. Shown on every page and sent with every ship."""

    name: str = "YSWS"
    slug: str = "ysws"
    tagline: str = "You Ship, We Ship."
    currency_name: str = "Tokens"
    currency_symbol: str = "TK"
    # The Ari track every ship is filed under (software, hardware, ...).
    track: str = "software"
    contact_email: str = ""
    slack_channel: str = ""


@dataclass(frozen=True, slots=True)
class EnvFlags:
    """Immutable snapshot of every static flag."""

    program: Program = field(default_factory=Program)

    # Operations
    maintenance_mode: bool = False
    site_disabled: bool = False
    review_backend: str = "local"  # local | external
    allow_signups: bool = True
    # Only accounts Hack Club Auth reports as verified may ship.
    require_verification: bool = False

    # Feature toggles
    enable_shop: bool = True
    airtable_sync_enabled: bool = False

    # Project rules (see apps/projects/checks.py). The defaults accept anything.
    lang_required: tuple[str, ...] = ()
    lang_min_ratio: float = 0.0
    lang_capped: tuple[str, ...] = ()
    lang_capped_max_ratio: float = 1.0
    source_extensions: tuple[str, ...] = ()
    min_source_files: int = 0
    min_ship_hours: float = 0.0
    ignore_langs: tuple[str, ...] = DEFAULT_IGNORE_LANGS
    project_checks: tuple[str, ...] = ()

    # Currency
    currency_per_hour: int = 5
    max_hours_per_project: int | None = None

    # Integrations
    github_token: str | None = field(default=None, repr=False)


def _load_program(env: Env) -> Program:
    name = env.str("PROGRAM_NAME", default="YSWS") or "YSWS"
    slug = env.str("PROGRAM_SLUG", default=None) or (
        re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "ysws"
    )
    if not _SLUG_RE.match(slug):
        env.errors.append(
            f"PROGRAM_SLUG: must be lower-case letters, digits and dashes (got {slug!r})"
        )
        slug = "ysws"
    return Program(
        name=name,
        slug=slug,
        tagline=env.str("PROGRAM_TAGLINE", default="You Ship, We Ship.") or "",
        currency_name=env.str("CURRENCY_NAME", default="Tokens") or "Tokens",
        currency_symbol=env.str("CURRENCY_SYMBOL", default="TK") or "TK",
        track=env.str("PROGRAM_TRACK", default="software") or "software",
        contact_email=env.str("PROGRAM_CONTACT_EMAIL", default="") or "",
        slack_channel=env.str("PROGRAM_SLACK_CHANNEL", default="") or "",
    )


def _extensions(values: list[str]) -> tuple[str, ...]:
    stripped = (value.strip() for value in values)
    return tuple(v if v.startswith(".") else f".{v}" for v in stripped if v)


def load_env_flags(env: Env) -> EnvFlags:
    """Build ``EnvFlags`` from ``env`` and record every invalid value on it."""
    review_backend = env.choice("REVIEW_BACKEND", choices=("local", "external"), default="local")
    lang_min_ratio = env.float("LANG_MIN_RATIO", default=0.0, minimum=0.0, maximum=1.0)
    capped_max = env.float("LANG_CAPPED_MAX_RATIO", default=1.0, minimum=0.0, maximum=1.0)
    min_source_files = env.int("MIN_SOURCE_FILES", default=0, minimum=0)
    min_ship_hours = env.float("MIN_SHIP_HOURS", default=0.0, minimum=0.0)
    currency_per_hour = env.int("CURRENCY_PER_HOUR", default=5, minimum=1)
    max_hours = env.int("MAX_HOURS_PER_PROJECT", default=None, minimum=1)

    lang_required = tuple(env.list("LANG_REQUIRED"))
    lang_capped = tuple(env.list("LANG_CAPPED"))
    source_extensions = _extensions(env.list("SOURCE_EXTENSIONS"))
    ignore_langs = tuple(
        env.list("IGNORE_LANGS", default=DEFAULT_IGNORE_LANGS) or DEFAULT_IGNORE_LANGS
    )

    if lang_min_ratio and not lang_required:
        env.errors.append("LANG_MIN_RATIO: needs LANG_REQUIRED (which languages count?)")
    if min_source_files and not source_extensions:
        env.errors.append("MIN_SOURCE_FILES: needs SOURCE_EXTENSIONS (which files count?)")
    overlap = {s.lower() for s in lang_required} & {s.lower() for s in lang_capped}
    if overlap:
        env.errors.append(
            f"LANG_REQUIRED / LANG_CAPPED: a language cannot be both ({', '.join(sorted(overlap))})"
        )
    if lang_min_ratio is not None and capped_max is not None and lang_capped:
        if lang_min_ratio + capped_max > 1.0 and capped_max < 1.0:
            env.errors.append(
                "LANG_MIN_RATIO + LANG_CAPPED_MAX_RATIO: cannot exceed 1.0 "
                f"(got {lang_min_ratio} + {capped_max})"
            )

    return EnvFlags(
        program=_load_program(env),
        maintenance_mode=env.bool("MAINTENANCE_MODE", default=False),
        site_disabled=env.bool("SITE_DISABLED", default=False),
        review_backend=review_backend,
        allow_signups=env.bool("ALLOW_SIGNUPS", default=True),
        require_verification=env.bool("REQUIRE_VERIFICATION", default=False),
        enable_shop=env.bool("ENABLE_SHOP", default=True),
        airtable_sync_enabled=env.bool("AIRTABLE_SYNC_ENABLED", default=False),
        lang_required=lang_required,
        lang_min_ratio=lang_min_ratio if lang_min_ratio is not None else 0.0,
        lang_capped=lang_capped,
        lang_capped_max_ratio=capped_max if capped_max is not None else 1.0,
        source_extensions=source_extensions,
        min_source_files=min_source_files if min_source_files is not None else 0,
        min_ship_hours=min_ship_hours if min_ship_hours is not None else 0.0,
        ignore_langs=ignore_langs,
        project_checks=tuple(env.list("PROJECT_CHECKS")),
        currency_per_hour=currency_per_hour if currency_per_hour is not None else 5,
        max_hours_per_project=max_hours,
        github_token=env.str("GITHUB_TOKEN", default=None),
    )
