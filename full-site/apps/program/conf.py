"""Live program settings: what the organizers entered in setup, else the env.

Code reads ``live.NAME`` where it used to read ``settings.NAME`` for anything an
organizer may change at runtime::

    from apps.program.conf import live
    live.CURRENCY_PER_HOUR

``FIELDS`` is the one list of what setup can change: its section, its type,
which setting it overrides and whether it is a credential. The API, the
validation, the ``.env`` export and the React setup console all follow it.

Each process keeps the row for ``PROGRAM_CONFIG_TTL_SECONDS`` (a few seconds),
so a change made in one worker reaches the others almost at once without a
query per attribute.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.db import DatabaseError

logger = logging.getLogger(__name__)

# -- the field list ------------------------------------------------------------

SECTIONS: tuple[tuple[str, str], ...] = (
    ("program", "Program"),
    ("currency", "Currency & payouts"),
    ("rules", "Ship rules"),
    ("signin", "Sign-in"),
    ("hackatime", "Hackatime"),
    ("reviews", "Reviews"),
    ("shop", "Shop"),
    ("integrations", "Integrations"),
    ("frontend", "Your frontend"),
)


@dataclass(frozen=True, slots=True)
class Field:
    key: str
    section: str
    kind: str  # str slug email url origin_list int float ratio date list ext_list bool choice
    label: str
    setting: str = ""  # the Django setting it overrides ("" = program attribute / derived)
    env: str = ""  # the env var name, for the .env export
    secret: bool = False
    help: str = ""
    choices: tuple[str, ...] = ()
    minimum: float | None = None
    max_length: int = 200


FIELDS: tuple[Field, ...] = (
    # Program
    Field("name", "program", "str", "Program name", env="PROGRAM_NAME", max_length=80),
    Field(
        "slug",
        "program",
        "slug",
        "Short id",
        env="PROGRAM_SLUG",
        help="Lower-case letters, digits and dashes. Sent to Ari with every ship.",
        max_length=63,
    ),
    Field("tagline", "program", "str", "Tagline", env="PROGRAM_TAGLINE"),
    Field(
        "track",
        "program",
        "str",
        "Ari track",
        env="PROGRAM_TRACK",
        help="The kind of projects you take: software, hardware, game, ...",
        max_length=40,
    ),
    Field("contact_email", "program", "email", "Contact email", env="PROGRAM_CONTACT_EMAIL"),
    Field(
        "slack_channel",
        "program",
        "str",
        "Slack channel",
        env="PROGRAM_SLACK_CHANNEL",
        help="Where participants find you, e.g. #my-ysws.",
        max_length=80,
    ),
    # Currency
    Field("currency_name", "currency", "str", "Currency name", env="CURRENCY_NAME", max_length=40),
    Field("currency_symbol", "currency", "str", "Symbol", env="CURRENCY_SYMBOL", max_length=12),
    Field(
        "currency_per_hour",
        "currency",
        "int",
        "Paid per approved hour",
        setting="CURRENCY_PER_HOUR",
        env="CURRENCY_PER_HOUR",
        minimum=1,
    ),
    Field(
        "max_hours_per_project",
        "currency",
        "int",
        "Hour cap per project",
        setting="MAX_HOURS_PER_PROJECT",
        env="MAX_HOURS_PER_PROJECT",
        help="Hours beyond this aren't paid. Leave empty for no cap.",
        minimum=1,
    ),
    # Ship rules
    Field(
        "lang_required",
        "rules",
        "list",
        "Required languages",
        setting="LANG_REQUIRED",
        env="LANG_REQUIRED",
        help="Hackatime language names, e.g. Java, Kotlin. Empty means any language.",
    ),
    Field(
        "lang_min_ratio",
        "rules",
        "ratio",
        "Minimum share of required languages",
        setting="LANG_MIN_RATIO",
        env="LANG_MIN_RATIO",
    ),
    Field(
        "lang_capped",
        "rules",
        "list",
        "Capped languages",
        setting="LANG_CAPPED",
        env="LANG_CAPPED",
        help="Languages that may only be a small part of a project (e.g. HTML, CSS).",
    ),
    Field(
        "lang_capped_max_ratio",
        "rules",
        "ratio",
        "Maximum share of capped languages",
        setting="LANG_CAPPED_MAX_RATIO",
        env="LANG_CAPPED_MAX_RATIO",
    ),
    Field(
        "source_extensions",
        "rules",
        "ext_list",
        "Source file extensions",
        setting="SOURCE_EXTENSIONS",
        env="SOURCE_EXTENSIONS",
        help="Counted in the repository, e.g. .java, .kt.",
    ),
    Field(
        "min_source_files",
        "rules",
        "int",
        "Minimum source files",
        setting="MIN_SOURCE_FILES",
        env="MIN_SOURCE_FILES",
        minimum=0,
    ),
    Field(
        "min_ship_hours",
        "rules",
        "float",
        "Minimum hours to ship",
        setting="MIN_SHIP_HOURS",
        env="MIN_SHIP_HOURS",
        minimum=0,
    ),
    Field(
        "hackatime_start_date",
        "rules",
        "date",
        "Count time from",
        setting="HACKATIME_START_DATE",
        env="HACKATIME_START_DATE",
        help="Hackatime hours before this day don't count.",
    ),
    # Sign-in
    Field(
        "hackclub_client_id",
        "signin",
        "str",
        "Hack Club Auth client id",
        setting="HACKCLUB_CLIENT_ID",
        env="HACKCLUB_CLIENT_ID",
    ),
    Field(
        "hackclub_client_secret",
        "signin",
        "str",
        "Hack Club Auth client secret",
        setting="HACKCLUB_CLIENT_SECRET",
        env="HACKCLUB_CLIENT_SECRET",
        secret=True,
    ),
    Field(
        "allow_signups",
        "signin",
        "bool",
        "Allow new sign-ups",
        setting="ALLOW_SIGNUPS",
        env="ALLOW_SIGNUPS",
    ),
    Field(
        "require_verification",
        "signin",
        "bool",
        "Only verified accounts can ship",
        setting="REQUIRE_VERIFICATION",
        env="REQUIRE_VERIFICATION",
        help="Hack Club Auth must report the participant as verified before a project ships.",
    ),
    # Hackatime
    Field(
        "hackatime_client_id",
        "hackatime",
        "str",
        "Hackatime client id",
        setting="HACKATIME_CLIENT_ID",
        env="HACKATIME_CLIENT_ID",
    ),
    Field(
        "hackatime_client_secret",
        "hackatime",
        "str",
        "Hackatime client secret",
        setting="HACKATIME_CLIENT_SECRET",
        env="HACKATIME_CLIENT_SECRET",
        secret=True,
    ),
    # Reviews
    Field(
        "review_backend",
        "reviews",
        "choice",
        "Who reviews ships",
        setting="REVIEW_BACKEND",
        env="REVIEW_BACKEND",
        choices=("local", "external"),
        help="local: your reviewers in /admin. external: Hack Club's Ari.",
    ),
    Field(
        "ari_program_id",
        "reviews",
        "str",
        "Ari program id",
        setting="ARI_PROGRAM_ID",
        env="ARI_PROGRAM_ID",
    ),
    Field(
        "ari_signing_secret",
        "reviews",
        "str",
        "Ari signing secret",
        setting="ARI_SIGNING_SECRET",
        env="ARI_SIGNING_SECRET",
        secret=True,
    ),
    Field(
        "ari_webhook_secret",
        "reviews",
        "str",
        "Ari webhook secret",
        setting="ARI_WEBHOOK_SECRET",
        env="ARI_WEBHOOK_SECRET",
        secret=True,
    ),
    # Integrations
    Field(
        "slack_signing_secret",
        "integrations",
        "str",
        "Slack signing secret",
        setting="SLACK_SIGNING_SECRET",
        env="SLACK_SIGNING_SECRET",
        secret=True,
    ),
    Field(
        "airtable_sync_enabled",
        "integrations",
        "bool",
        "Sync to Airtable",
        setting="AIRTABLE_SYNC_ENABLED",
        env="AIRTABLE_SYNC_ENABLED",
    ),
    Field(
        "airtable_base_id",
        "integrations",
        "str",
        "Airtable base id",
        setting="AIRTABLE_BASE_ID",
        env="AIRTABLE_BASE_ID",
    ),
    Field(
        "airtable_api_key",
        "integrations",
        "str",
        "Airtable API key",
        setting="AIRTABLE_API_KEY",
        env="AIRTABLE_API_KEY",
        secret=True,
    ),
    # Frontend
    Field(
        "site_url",
        "frontend",
        "url",
        "Public URL of this backend",
        help="The address people's browsers use, e.g. https://api.my-ysws.dev. "
        "Sign-in callback URLs are built from it.",
    ),
    Field(
        "frontend_url",
        "frontend",
        "url_or_path",
        "Send people here after sign-in",
        setting="AUTH_POST_LOGIN_REDIRECT",
        env="AUTH_POST_LOGIN_REDIRECT",
        help="Your frontend's page for signed-in people, e.g. https://my-ysws.dev/dashboard.",
    ),
    Field(
        "frontend_origins",
        "frontend",
        "origin_list",
        "Frontend origins",
        help="Origins your frontend is served from, e.g. https://my-ysws.dev. "
        "They may call the API (CORS), post forms (CSRF) and be sent back to after sign-in.",
    ),
)

BY_KEY: dict[str, Field] = {f.key: f for f in FIELDS}
BY_SETTING: dict[str, Field] = {f.setting: f for f in FIELDS if f.setting}
PROGRAM_KEYS = (
    "name",
    "slug",
    "tagline",
    "track",
    "contact_email",
    "slack_channel",
    "currency_name",
    "currency_symbol",
)

AUTH_CALLBACK_PATH = "/api/v1/auth/callback"
HACKATIME_CALLBACK_PATH = "/api/v1/hackatime/callback"


# -- reading -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Snapshot:
    values: dict[str, Any]
    secrets: dict[str, str]

    def has(self, key: str) -> bool:
        field = BY_KEY[key]
        return key in (self.secrets if field.secret else self.values)

    def raw(self, key: str) -> Any:
        field = BY_KEY[key]
        return (self.secrets if field.secret else self.values).get(key)


EMPTY = Snapshot({}, {})
_lock = threading.Lock()
_state: dict[str, Any] = {"at": 0.0, "snap": None}


def invalidate() -> None:
    with _lock:
        _state["snap"] = None


def snapshot() -> Snapshot:
    ttl = float(getattr(settings, "PROGRAM_CONFIG_TTL_SECONDS", 5))
    now = time.monotonic()
    with _lock:
        snap = _state["snap"]
        if snap is not None and now - _state["at"] < ttl:
            return snap
    snap = _read()
    with _lock:
        _state["snap"], _state["at"] = snap, now
    return snap


def _read() -> Snapshot:
    from apps.program.models import SINGLETON_ID, ProgramConfig

    rows = ProgramConfig.objects.filter(pk=SINGLETON_ID)
    try:
        values = rows.values_list("values", flat=True).first()
    except (DatabaseError, RuntimeError):
        # Not migrated yet, the database is down, or a database-free test
        # (pytest-django raises RuntimeError there): the env still works.
        return EMPTY
    if values is None:
        return EMPTY
    try:
        row = rows.only("secret_blob").first()
        stored_secrets = row.secrets if row else {}
    except Exception:
        logger.exception("program setup credentials could not be decrypted; using the env")
        stored_secrets = {}
    return Snapshot(dict(values or {}), stored_secrets)


def _to_setting(field: Field, value: Any) -> Any:
    if value is None:
        return None
    if field.kind in ("list", "ext_list", "origin_list"):
        return tuple(value)
    if field.kind == "date":
        return dt.date.fromisoformat(value)
    if field.kind in ("ratio", "float"):
        return float(value)
    if field.kind == "int":
        return int(value)
    return value


class _Live:
    """Attribute access to every overridable setting, plus a few derived ones."""

    def __getattr__(self, name: str) -> Any:
        if name == "PROGRAM":
            return self._program()
        if name == "HACKCLUB_REDIRECT_URI":
            return self._callback(AUTH_CALLBACK_PATH, "HACKCLUB_REDIRECT_URI")
        if name == "HACKATIME_REDIRECT_URI":
            return self._callback(HACKATIME_CALLBACK_PATH, "HACKATIME_REDIRECT_URI")
        if name == "SITE_URL":
            return snapshot().values.get("site_url") or ""
        if name == "FRONTEND_ORIGINS":
            return tuple(snapshot().values.get("frontend_origins") or ())
        field = BY_SETTING.get(name)
        if field is None:
            raise AttributeError(name)
        snap = snapshot()
        if snap.has(field.key):
            return _to_setting(field, snap.raw(field.key))
        return getattr(settings, name)

    def _program(self):
        base = settings.PROGRAM
        values = snapshot().values
        overrides = {k: values[k] for k in PROGRAM_KEYS if values.get(k)}
        return dataclasses.replace(base, **overrides) if overrides else base

    def _callback(self, path: str, setting: str) -> str | None:
        site = snapshot().values.get("site_url")
        if site:
            return site.rstrip("/") + path
        return getattr(settings, setting)


live = _Live()
