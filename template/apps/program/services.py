"""Reading, validating and saving the organizer's setup.

The one rule every save follows: the *combined* result (setup over env) must
be a coherent program, the same checks ``config.flags`` applies to the env, so
a bad edit is refused as a whole with every problem listed.
"""

from __future__ import annotations

import datetime as dt
import re
import secrets
import time
from typing import Any
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.program import conf
from apps.program.conf import BY_KEY, FIELDS, SECTIONS, live
from apps.program.models import ProgramConfig

SETUP_SESSION_KEY = "program_setup_unlocked_at"
SETUP_SESSION_TTL = 2 * 60 * 60
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_ORIGIN_RE = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d{1,5})?$")


class SetupInvalid(Exception):
    def __init__(self, errors: dict[str, str]):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


# -- cleaning one value -----------------------------------------------------------


def _no_control_chars(text: str) -> str:
    # Setup values are single-line; a newline would let one value write extra
    # lines (such as SECRET_KEY=...) into the exported .env.
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ValueError("can't contain line breaks or control characters")
    return text


def _clean_list(value: Any) -> list[str]:
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list | tuple):
        raise ValueError("must be a list")
    out: list[str] = []
    for item in value:
        text = _no_control_chars(str(item).strip())
        if text and text not in out:
            if len(text) > 100:
                raise ValueError(f"{text[:20]}... is too long")
            out.append(text)
    if len(out) > 50:
        raise ValueError("at most 50 entries")
    return out


def _secure_needed() -> bool:
    return not settings.DEBUG and getattr(settings, "ENVIRONMENT", "") == "prod"


def clean_value(field: conf.Field, value: Any) -> Any:
    """Return the stored form of ``value`` for ``field`` or raise ``ValueError``."""
    kind = field.kind
    if kind == "bool":
        if not isinstance(value, bool):
            raise ValueError("must be true or false")
        return value
    if kind in ("int", "float", "ratio"):
        if isinstance(value, bool) or value in ("", None):
            raise ValueError("must be a number")
        try:
            number = int(value) if kind == "int" else float(value)
        except (TypeError, ValueError):
            raise ValueError("must be a number") from None
        if kind == "int" and isinstance(value, float) and not float(value).is_integer():
            raise ValueError("must be a whole number")
        if kind == "ratio" and not 0.0 <= number <= 1.0:
            raise ValueError("must be between 0 and 1")
        if field.minimum is not None and number < field.minimum:
            raise ValueError(f"must be at least {field.minimum:g}")
        if number > 1_000_000:
            raise ValueError("is too large")
        return number
    if kind == "date":
        try:
            return dt.date.fromisoformat(str(value)).isoformat()
        except ValueError:
            raise ValueError("must be a date (YYYY-MM-DD)") from None
    if kind == "list":
        return _clean_list(value)
    if kind == "ext_list":
        return [v if v.startswith(".") else f".{v}" for v in _clean_list(value)]
    if kind == "origin_list":
        origins = [v.rstrip("/") for v in _clean_list(value)]
        for origin in origins:
            if not _ORIGIN_RE.match(origin):
                raise ValueError(f"{origin!r} is not an origin like https://my-ysws.dev")
            if _secure_needed() and not origin.startswith("https://"):
                raise ValueError(f"{origin!r} must use https://")
        return origins
    if kind == "choice":
        if value not in field.choices:
            raise ValueError(f"must be one of {', '.join(field.choices)}")
        return value

    if not isinstance(value, str):
        raise ValueError("must be text")
    text = _no_control_chars(value.strip())
    if not text:
        raise ValueError("can't be empty (clear it instead)")
    if len(text) > (field.max_length if not field.secret else 4096):
        raise ValueError(f"must be at most {field.max_length} characters")
    if kind == "slug" and not _SLUG_RE.match(text):
        raise ValueError("lower-case letters, digits and dashes only")
    if kind == "email":
        try:
            validate_email(text)
        except ValidationError:
            raise ValueError("isn't an email address") from None
    if kind in ("url", "url_or_path"):
        if kind == "url_or_path" and text.startswith("/") and not text.startswith("//"):
            return text
        parts = urlsplit(text)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("must be a full URL like https://my-ysws.dev")
        if _secure_needed() and parts.scheme != "https":
            raise ValueError("must use https://")
        return text.rstrip("/") if kind == "url" else text
    return text


# -- whole-program checks -----------------------------------------------------------


def _effective(values: dict, key: str) -> Any:
    field = BY_KEY[key]
    if key in values:
        return conf._to_setting(field, values[key])
    return getattr(settings, field.setting)


def coherence_errors(values: dict) -> dict[str, str]:
    """The cross-field rules ``config.flags`` applies to the env, on the merged result."""
    errors: dict[str, str] = {}
    required = _effective(values, "lang_required") or ()
    capped = _effective(values, "lang_capped") or ()
    min_ratio = _effective(values, "lang_min_ratio") or 0.0
    capped_max = _effective(values, "lang_capped_max_ratio")
    capped_max = 1.0 if capped_max is None else capped_max
    if min_ratio and not required:
        errors["lang_min_ratio"] = "needs at least one required language"
    if (_effective(values, "min_source_files") or 0) and not _effective(
        values, "source_extensions"
    ):
        errors["min_source_files"] = "needs source file extensions (which files count?)"
    overlap = {s.lower() for s in required} & {s.lower() for s in capped}
    if overlap:
        errors["lang_capped"] = f"a language can't be required and capped ({', '.join(overlap)})"
    if capped and capped_max < 1.0 and min_ratio + capped_max > 1.0:
        errors["lang_capped_max_ratio"] = (
            f"required share + capped share can't exceed 1 ({min_ratio:g} + {capped_max:g})"
        )
    return errors


# -- saving ---------------------------------------------------------------------------


def apply_changes(changes: dict[str, Any], *, user=None) -> ProgramConfig:
    """Apply ``{key: value}``; ``None`` resets a key to its env default."""
    errors: dict[str, str] = {}
    unknown = [k for k in changes if k not in BY_KEY]
    for key in unknown:
        errors[key] = "isn't a setup field"

    with transaction.atomic():
        row = ProgramConfig.objects.select_for_update().filter(pk=1).first() or (
            ProgramConfig.load()
        )
        values = dict(row.values or {})
        stored_secrets = row.secrets
        for key, raw in changes.items():
            field = BY_KEY.get(key)
            if field is None:
                continue
            target = stored_secrets if field.secret else values
            if raw is None or (isinstance(raw, str) and not raw.strip() and field.kind != "bool"):
                target.pop(key, None)
                continue
            try:
                target[key] = clean_value(field, raw)
            except ValueError as exc:
                errors[key] = str(exc)
        errors.update({k: v for k, v in coherence_errors(values).items() if k not in errors})
        if errors:
            raise SetupInvalid(errors)
        row.values = values
        row.secrets = stored_secrets
        if user is not None and getattr(user, "is_authenticated", False):
            row.updated_by = user
        try:
            row.save()
        except RuntimeError as exc:  # no FIELD_ENCRYPTION_KEYS to store credentials with
            secret_keys = [k for k in changes if k in BY_KEY and BY_KEY[k].secret]
            raise SetupInvalid(
                dict.fromkeys(secret_keys or ["values"], f"can't be stored: {exc}")
            ) from None
    conf.invalidate()
    return row


# -- describing -----------------------------------------------------------------------


def _json_safe(value: Any) -> Any:
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


def describe(request=None) -> dict:
    """Everything the setup console shows: fields, effective values, links, checklist."""
    snap = conf.snapshot()
    fields = []
    for f in FIELDS:
        item: dict[str, Any] = {
            "key": f.key,
            "section": f.section,
            "kind": f.kind,
            "label": f.label,
            "help": f.help,
            "secret": f.secret,
            "choices": list(f.choices),
            "env": f.env,
            "source": "setup" if snap.has(f.key) else "default",
        }
        if f.secret:
            env_value = getattr(settings, f.setting, None) if f.setting else None
            item["is_set"] = snap.has(f.key) or bool(env_value)
            item["value"] = None
        else:
            item["value"] = _json_safe(_current(f, snap))
        fields.append(item)
    return {
        "sections": [{"key": k, "label": label} for k, label in SECTIONS],
        "fields": fields,
        "links": links(request),
        "checklist": checklist(),
        "shop": shop_state(),
    }


def _current(field: conf.Field, snap: conf.Snapshot) -> Any:
    if snap.has(field.key):
        return snap.raw(field.key)
    if field.key in conf.PROGRAM_KEYS:
        return getattr(settings.PROGRAM, field.key)
    if field.setting:
        return getattr(settings, field.setting, None)
    return None


def site_url(request=None) -> str:
    if live.SITE_URL:
        return live.SITE_URL
    if request is not None:
        return request.build_absolute_uri("/").rstrip("/")
    return ""


def links(request=None) -> dict[str, str]:
    """URLs organizers paste into other services' settings."""
    base = site_url(request)
    return {
        "site_url": base,
        "hackclub_callback": live.HACKCLUB_REDIRECT_URI or base + conf.AUTH_CALLBACK_PATH,
        "hackatime_callback": live.HACKATIME_REDIRECT_URI or base + conf.HACKATIME_CALLBACK_PATH,
        "ari_webhook": base + "/api/v1/webhooks/ari",
        "slack_events": base + "/api/v1/slack/events",
        "slack_interactive": base + "/api/v1/slack/interactive",
        "login": base + "/api/v1/auth/login",
        "logout": base + "/api/v1/auth/logout",
        "session": base + "/api/v1/session",
        "openapi": base + "/api/v1/schema",
        "api_docs": base + "/api/v1/docs",
        "admin_panel": base + "/admin",
    }


def shop_state() -> dict:
    from apps.common.flags import SHOP_OPEN, flag_enabled
    from apps.shop.models import ShopItem

    return {
        "open": flag_enabled(SHOP_OPEN),
        "enabled_by_env": bool(settings.ENABLE_SHOP),
        "items": ShopItem.objects.count(),
        "active_items": ShopItem.objects.filter(is_active=True).count(),
    }


def set_shop_open(is_open: bool) -> None:
    from waffle import get_waffle_flag_model

    from apps.common.flags import SHOP_OPEN

    flag, _ = get_waffle_flag_model().objects.get_or_create(name=SHOP_OPEN)
    flag.everyone = bool(is_open)
    flag.save()


def admin_exists() -> bool:
    User = get_user_model()
    return User.objects.filter(
        Q(is_superuser=True) | Q(role="admin"), is_active=True, is_banned=False
    ).exists()


def checklist() -> list[dict]:
    snap = conf.snapshot()
    program_named = snap.has("name") or settings.PROGRAM.name != "YSWS"
    signin_ready = bool(
        live.HACKCLUB_CLIENT_ID and live.HACKCLUB_CLIENT_SECRET and live.HACKCLUB_REDIRECT_URI
    )
    hackatime_ready = bool(
        live.HACKATIME_CLIENT_ID and live.HACKATIME_CLIENT_SECRET and live.HACKATIME_REDIRECT_URI
    )
    external = live.REVIEW_BACKEND == "external"
    reviews_ready = (not external) or bool(
        live.ARI_PROGRAM_ID and live.ARI_SIGNING_SECRET and live.ARI_WEBHOOK_SECRET
    )
    # Defaults accept anything, so "done" means someone chose a rule here or in the env.
    rules_set = any(snap.has(f.key) for f in FIELDS if f.section == "rules") or any(
        getattr(settings, name)
        for name in (
            "LANG_REQUIRED",
            "LANG_CAPPED",
            "SOURCE_EXTENSIONS",
            "MIN_SOURCE_FILES",
            "MIN_SHIP_HOURS",
            "HACKATIME_START_DATE",
        )
    )
    shop = shop_state()
    return [
        {
            "key": "program",
            "label": "Name your program",
            "done": program_named,
            "required": True,
            "section": "program",
        },
        {
            "key": "currency",
            "label": "Pick a currency and a rate",
            "done": snap.has("currency_name")
            or snap.has("currency_per_hour")
            or settings.PROGRAM.currency_name != "Tokens",
            "required": False,
            "section": "currency",
        },
        {
            "key": "rules",
            "label": "Decide what a project must be",
            "done": rules_set,
            "required": False,
            "section": "rules",
        },
        {
            "key": "signin",
            "label": "Connect Hack Club Auth",
            "done": signin_ready,
            "required": True,
            "section": "signin",
        },
        {
            "key": "admin",
            "label": "Claim the first admin account",
            "done": admin_exists(),
            "required": True,
            "section": "signin",
        },
        {
            "key": "hackatime",
            "label": "Connect Hackatime",
            "done": hackatime_ready,
            "required": True,
            "section": "hackatime",
        },
        {
            "key": "reviews",
            "label": "Set up reviews",
            "done": reviews_ready,
            "required": True,
            "section": "reviews",
        },
        {
            "key": "shop",
            "label": "Stock the shop",
            "done": shop["active_items"] > 0,
            "required": False,
            "section": "shop",
        },
        {
            "key": "frontend",
            "label": "Point your frontend at the API",
            "done": bool(snap.values.get("site_url")),
            "required": False,
            "section": "frontend",
        },
    ]


def _one_line(text: str) -> str:
    return "".join(c if c.isprintable() else " " for c in str(text))


def _env_line(name: str, text: str) -> str:
    """One ``NAME='value'`` line that sh, python-dotenv and compose read literally.

    Single quotes stop every expansion ($VAR, $(...), backticks, ;) in all of
    them, so a setup value can't run commands when the file is sourced. A value
    that itself holds a single quote can't be written portably, so it is left
    for the operator to fill in.
    """
    text = _one_line(text)
    if "'" in text:
        return f"# {name}=  (contains a single quote; set it by hand)"
    return f"{name}='{text}'"


def env_export() -> str:
    """The effective config as a ``.env``; credentials are named, never written."""
    snap = conf.snapshot()
    lines = [
        f"# {_one_line(live.PROGRAM.name)}: exported from setup"
        f" on {timezone.now():%Y-%m-%d %H:%M} UTC",
        "# Credentials are not exported; fill them in from your secret store.",
    ]
    for section_key, label in SECTIONS:
        section_fields = [f for f in FIELDS if f.section == section_key and f.env]
        if not section_fields:
            continue
        lines += ["", f"# {label}"]
        for f in section_fields:
            if f.secret:
                state = (
                    "set" if (snap.has(f.key) or getattr(settings, f.setting, None)) else "unset"
                )
                lines.append(f"# {f.env}=  ({state})")
                continue
            value = _json_safe(_current(f, snap))
            if value is None:
                lines.append(f"# {f.env}=")
                continue
            if isinstance(value, list):
                text = ",".join(value)
            elif isinstance(value, bool):
                text = "true" if value else "false"
            else:
                text = str(value)
            lines.append(_env_line(f.env, text))
    if snap.values.get("site_url"):
        lines += [
            "",
            "# Derived from the public URL",
            _env_line("HACKCLUB_REDIRECT_URI", live.HACKCLUB_REDIRECT_URI or ""),
            _env_line("HACKATIME_REDIRECT_URI", live.HACKATIME_REDIRECT_URI or ""),
        ]
    origins = snap.values.get("frontend_origins")
    if origins:
        lines.append(_env_line("CORS_ALLOWED_ORIGINS", ",".join(origins)))
    return "\n".join(lines) + "\n"


# -- first-run access ---------------------------------------------------------------


def new_setup_code() -> str:
    """Make (and store the hash of) a fresh one-time setup code; return it."""
    code = "-".join(secrets.token_hex(3) for _ in range(3))
    row = ProgramConfig.load()
    row.setup_code_hash = make_password(code)
    row.save(update_fields=["setup_code_hash", "updated_at"])
    return code


def check_setup_code(code: str) -> bool:
    code = (code or "").strip().lower()
    if not code:
        return False
    env_code = getattr(settings, "SETUP_CODE", None)
    if env_code and secrets.compare_digest(code.encode(), env_code.strip().lower().encode()):
        return True
    row = ProgramConfig.objects.filter(pk=1).first()
    return bool(row and row.setup_code_hash and check_password(code, row.setup_code_hash))


def session_unlocked(request) -> bool:
    at = request.session.get(SETUP_SESSION_KEY)
    return bool(at) and time.time() - float(at) < SETUP_SESSION_TTL


def can_edit(request) -> bool:
    user = request.user
    if user.is_authenticated and user.is_active and getattr(user, "is_admin_role", False):
        return True
    return session_unlocked(request) and not admin_exists()


def claim_admin_if_unlocked(request, user) -> bool:
    """After sign-in: the first person through an unlocked setup becomes admin."""
    if not session_unlocked(request):
        return False
    request.session.pop(SETUP_SESSION_KEY, None)
    from apps.audit.services import ACCOUNT_ROLE_CHANGED, record_audit

    with transaction.atomic():
        if admin_exists():
            return False
        User = get_user_model()
        locked = User.objects.select_for_update().get(pk=user.pk)
        old_role = locked.role
        locked.role = "admin"
        locked.is_staff = True
        locked.is_superuser = True
        locked.save(update_fields=["role", "is_staff", "is_superuser"])
        row = ProgramConfig.load()
        row.admin_claimed_at = timezone.now()
        row.setup_code_hash = ""
        row.save(update_fields=["admin_claimed_at", "setup_code_hash", "updated_at"])
        record_audit(
            ACCOUNT_ROLE_CHANGED,
            actor=locked,
            request=request,
            target=locked,
            metadata={"from": old_role, "to": "admin", "via": "setup"},
        )
    user.role, user.is_staff, user.is_superuser = "admin", True, True
    return True
