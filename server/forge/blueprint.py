"""The builder's form, as one JSON *blueprint*, and its translation to ``ysws.json``.

The generated backend validates its own ``ysws.json`` and environment at boot.
To make sure a blueprint that passes here also boots there, this module runs
the template's own validators (``config.spec.parse_spec`` and
``config.flags.load_env_flags``) on the result instead of re-implementing them.
"""

from __future__ import annotations

import copy
import importlib
import re
import sys
from functools import cache
from typing import Any
from urllib.parse import urlsplit

from django.conf import settings

DEFAULT_BLUEPRINT: dict[str, Any] = {
    "program": {
        "name": "",
        "slug": "",
        "tagline": "You Ship, We Ship.",
        "track": "software",
        "contact_email": "",
        "slack_channel": "",
    },
    "currency": {"name": "Tokens", "symbol": "TK", "per_hour": 5, "max_hours": None},
    "rules": {
        "lang_required": [],
        "lang_min_ratio": 0,
        "lang_capped": [],
        "lang_capped_max_ratio": 1,
        "source_extensions": [],
        "min_source_files": 0,
        "min_ship_hours": 0,
        "hackatime_start_date": None,
    },
    "signin": {"allow_signups": True, "require_verification": True},
    "reviews": {
        "mode": "own",
        "stages": ["fraud", "first_pass", "second_pass"],
        "claim_minutes": 60,
        "draft_minutes": 24 * 60,
        # Reviewers must have signed the Hack Club NDA, checked through this
        # NDA service (empty = the builder's own NDA_API_BASE).
        "require_nda": True,
        "nda_api_base": "",
        # The review team (Slack IDs or emails): at least one person per review
        # stage, since each review stage needs a different reviewer.
        "reviewers": [],
        # mode "other": another review platform, read from its docs. Holds the
        # analysis (see forge/platform_docs.py), not the docs themselves.
        "platform": None,
    },
    "reviewer_pay": {"enabled": False, "per_review": 2},
    "multipliers": {
        "quality": {"enabled": False, "min": 0.5, "max": 2, "default": 1},
        "first_ship": {"enabled": False, "multiplier": 1.5},
        "streak": {"enabled": False, "step": 0.1, "max": 1.5},
        "events": False,
    },
    "events": [],
    "fraud": {
        "max_hours_per_day": 14,
        "max_hours_per_source_file": 10,
        "flag_untrusted_hackatime": True,
        "flag_shared_repos": True,
    },
    "modules": {"shop": True, "slack": True, "airtable": False},
    # Extra questions participants answer when shipping (see the template's
    # config/spec.py for the shape).
    "ship_fields": [],
    # Payout steps, in order. Multiplier blocks use "multipliers" settings.
    "payouts": {"blocks": []},
    # The starter participant site generated next to the backend (site/).
    "frontend": {
        "enabled": True,
        "accent": "#ec3750",
        "logo": "",
        "theme": "auto",
        "hero_title": "Build something.|We ship you rewards.",
        "hero_text": "",
        "sections": {"shop": True, "wallet": True, "rules": True},
    },
}

OLD_DEFAULT_ACCENT = "#ea580c"
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


@cache
def _template_modules():
    """Import the template's ``config.spec`` / ``config.flags`` / ``config.env``."""
    path = str(settings.TEMPLATE_DIR)
    if path not in sys.path:
        sys.path.insert(0, path)
    return (
        importlib.import_module("config.spec"),
        importlib.import_module("config.flags"),
        importlib.import_module("config.env"),
    )


def merged(blueprint: dict) -> dict:
    """The blueprint over the defaults, one level deep per section."""
    out = copy.deepcopy(DEFAULT_BLUEPRINT)
    for key, value in (blueprint or {}).items():
        if key not in out:
            continue
        if isinstance(out[key], dict) and isinstance(value, dict):
            for sub, sub_value in value.items():
                if sub in out[key]:
                    if isinstance(out[key][sub], dict) and isinstance(sub_value, dict):
                        out[key][sub] = {**out[key][sub], **sub_value}
                    else:
                        out[key][sub] = sub_value
        else:
            out[key] = value
    # The starter site's old default accent becomes today's (Hack Club Red); a
    # colour someone picked stays. (web/src/blueprint.ts withDefaults mirrors this.)
    if str(out["frontend"].get("accent") or "").lower() == OLD_DEFAULT_ACCENT:
        out["frontend"]["accent"] = DEFAULT_BLUEPRINT["frontend"]["accent"]
    return out


_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _frontend_errors(fe) -> list[str]:
    if not isinstance(fe, dict):
        return ["frontend: must be an object"]
    errors = []
    if not _HEX.match(str(fe.get("accent") or "")):
        errors.append("frontend.accent: a colour like #ec3750")
    if len(str(fe.get("logo") or "")) > 2:
        errors.append("frontend.logo: one or two characters (a letter or an emoji)")
    if fe.get("theme") not in ("auto", "light", "dark"):
        errors.append("frontend.theme: auto, light or dark")
    for key, limit in (("hero_title", 120), ("hero_text", 300)):
        if len(str(fe.get(key) or "")) > limit:
            errors.append(f"frontend.{key}: at most {limit} characters")
    if not isinstance(fe.get("sections"), dict):
        errors.append("frontend.sections: must be an object")
    return errors


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:63] or "ysws"


def _env(bp: dict) -> dict[str, Any]:
    p, c, r, s = bp["program"], bp["currency"], bp["rules"], bp["signin"]
    env: dict[str, Any] = {
        "PROGRAM_NAME": p["name"],
        "PROGRAM_SLUG": p["slug"] or slugify(p["name"]),
        "PROGRAM_TAGLINE": p["tagline"],
        "PROGRAM_TRACK": p["track"],
        "PROGRAM_CONTACT_EMAIL": p["contact_email"],
        "PROGRAM_SLACK_CHANNEL": p["slack_channel"],
        "CURRENCY_NAME": c["name"],
        "CURRENCY_SYMBOL": c["symbol"],
        "CURRENCY_PER_HOUR": c["per_hour"],
        "LANG_REQUIRED": r["lang_required"],
        "LANG_MIN_RATIO": r["lang_min_ratio"],
        "LANG_CAPPED": r["lang_capped"],
        "LANG_CAPPED_MAX_RATIO": r["lang_capped_max_ratio"],
        "SOURCE_EXTENSIONS": r["source_extensions"],
        "MIN_SOURCE_FILES": r["min_source_files"],
        "MIN_SHIP_HOURS": r["min_ship_hours"],
        "ALLOW_SIGNUPS": bool(s["allow_signups"]),
        "REQUIRE_VERIFICATION": bool(s["require_verification"]),
    }
    if c.get("max_hours"):
        env["MAX_HOURS_PER_PROJECT"] = c["max_hours"]
    if r.get("hackatime_start_date"):
        env["HACKATIME_START_DATE"] = r["hackatime_start_date"]
    return env


def _structural_errors(bp: dict) -> list[str]:
    errors = []
    p = bp["program"]
    name = str(p.get("name") or "").strip()
    if not name:
        errors.append("program.name: give your program a name")
    elif len(name) > 80:
        errors.append("program.name: at most 80 characters")
    slug = p.get("slug") or slugify(name)
    if not _SLUG_RE.match(slug):
        errors.append("program.slug: lower-case letters, digits and dashes only")
    for key in ("tagline", "track", "contact_email", "slack_channel"):
        if not isinstance(p.get(key) or "", str) or len(p.get(key) or "") > 200:
            errors.append(f"program.{key}: must be text (at most 200 characters)")
    for section in (
        "program",
        "currency",
        "rules",
        "signin",
        "reviews",
        "reviewer_pay",
        "multipliers",
        "fraud",
        "modules",
    ):
        if not isinstance(bp.get(section), dict):
            errors.append(f"{section}: must be an object")
    c = bp["currency"]
    for key in ("name", "symbol"):
        if not str(c.get(key) or "").strip():
            errors.append(f"currency.{key}: can't be empty")
    if not isinstance(bp.get("events"), list):
        errors.append("events: must be a list")
    elif len(bp["events"]) > 50:
        errors.append("events: at most 50")
    return errors


def to_ysws(blueprint: dict) -> tuple[dict, list[str]]:
    """``(ysws_json, errors)``: the generated backend's blueprint file, checked."""
    bp = merged(blueprint)
    errors = _structural_errors(bp)
    if errors:
        return {}, errors

    env_block = _env(bp)
    reviews = dict(bp["reviews"])
    platform = reviews.pop("platform", None)
    if reviews.get("mode") == "other":
        # The backend runs its own review pipeline until the platform is wired
        # in; the analysis goes into the repo as a plan (forge/render.py).
        if not isinstance(platform, dict) or not platform.get("platform_name"):
            errors.append("reviews.platform: analyze the review platform's docs first")
        reviews["mode"] = "own"
    nda_base = str(reviews.pop("nda_api_base", "") or settings.NDA_API_BASE or "").rstrip("/")
    nda_base = nda_base.removesuffix("/api/v1/nda_status").rstrip("/")
    if reviews["mode"] == "own" and reviews.get("require_nda"):
        parts = urlsplit(nda_base)
        local = parts.hostname in ("localhost", "127.0.0.1")
        if (
            not parts.netloc
            or parts.scheme not in ("https", "http")
            or (parts.scheme == "http" and not local)
        ):
            errors.append(
                "reviews.nda_api_base: give the NDA service's https URL "
                "(or turn off the reviewer NDA check)"
            )
        else:
            env_block["NDA_API_BASE"] = nda_base
    # Keep going: the template's own checks below report everything else too.
    # The payout blocks decide which multipliers are on; their settings stay
    # in "multipliers".
    blocks = bp["payouts"].get("blocks") if isinstance(bp["payouts"], dict) else None
    multipliers = copy.deepcopy(bp["multipliers"])
    if isinstance(blocks, list):
        types = {b.get("type") for b in blocks if isinstance(b, dict)}
        for name in ("quality", "first_ship", "streak"):
            if isinstance(multipliers.get(name), dict):
                multipliers[name]["enabled"] = name in types
        multipliers["events"] = "events" in types
    frontend_errors = _frontend_errors(bp["frontend"])
    ysws = {
        "version": 1,
        "env": env_block,
        "reviews": reviews,
        "reviewer_pay": bp["reviewer_pay"],
        "multipliers": multipliers,
        "ship_fields": bp["ship_fields"],
        "payouts": bp["payouts"],
        "events": bp["events"],
        "fraud": bp["fraud"],
        "modules": bp["modules"],
    }
    spec_mod, flags_mod, env_mod = _template_modules()
    environ: dict[str, str] = {}
    try:
        spec = spec_mod.parse_spec(ysws)
        environ = spec_mod.spec_env_defaults(spec)
    except spec_mod.SpecError as exc:
        errors.extend(exc.errors)
        # Still check the env block, so every problem shows at once.
        try:
            environ = spec_mod.parse_spec({"env": ysws["env"]}).env
        except spec_mod.SpecError as env_exc:
            errors.extend(env_exc.errors)
    env = env_mod.Env(environ={k: v for k, v in environ.items() if v != ""})
    flags_mod.load_env_flags(env)
    errors.extend(env.errors)
    errors.extend(frontend_errors)
    return ysws, errors


def summary(blueprint: dict) -> dict:
    """What the generated backend will have, for the builder's preview."""
    bp = merged(blueprint)
    own = bp["reviews"]["mode"] == "own"
    endpoints = [
        ("GET", "/api/v1/session", "Program, rules, signed-in user, CSRF token"),
        ("GET", "/api/v1/auth/login", "Hack Club Auth sign-in"),
        ("GET/POST", "/api/v1/projects/", "Participants' projects"),
        ("POST", "/api/v1/projects/{id}/ship/", "Ship for review"),
        ("GET", "/api/v1/ledger/", "Currency history"),
        ("GET", "/api/v1/payouts", "Rates, multipliers and events in force"),
    ]
    if bp["modules"]["shop"]:
        endpoints += [
            ("GET", "/api/v1/shop/items/", "Shop items"),
            ("POST", "/api/v1/shop/orders/", "Buy"),
        ]
    if own:
        endpoints += [
            ("GET", "/api/v1/review/queue", "Reviewer queue"),
            ("POST", "/api/v1/review/passes/{id}/claim", "Claim a review"),
            ("POST", "/api/v1/review/passes/{id}/decide", "Approve, request changes, reject"),
            ("GET", "/review", "Built-in reviewer panel"),
        ]
    else:
        endpoints.append(("POST", "/api/v1/webhooks/ari", "Ari review decisions"))
    block_types = {b.get("type") for b in bp["payouts"].get("blocks") or [] if isinstance(b, dict)}
    if "events" in block_types:
        endpoints.append(("GET/POST", "/api/v1/admin/payout-events", "Manage payout events"))
    if bp["modules"]["slack"]:
        endpoints.append(("POST", "/api/v1/slack/events", "Slack events"))
    endpoints += [
        ("GET/PATCH", "/api/v1/setup", "Organizer setup (change any of this later)"),
        ("GET", "/api/v1/docs", "Interactive API reference"),
    ]
    if bp["frontend"].get("enabled"):
        endpoints.append(("GET", "/app/", "Starter participant site"))
    return {
        "endpoints": [{"method": a, "path": b, "what": c} for a, b, c in endpoints],
        "slug": bp["program"]["slug"] or slugify(bp["program"]["name"]),
    }
