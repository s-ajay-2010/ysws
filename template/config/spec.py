"""The program's blueprint: ``ysws.json`` at the project root.

The YSWS builder writes this file when it generates a backend; organizers can
edit it by hand afterwards. It holds the choices that shape the backend:

* ``env`` - defaults for any environment variable (program name, currency,
  ship rules, ...). A real environment variable always wins.
* ``reviews`` - Ari, or the program's own review pipeline and its stage order.
* ``reviewer_pay`` - what a reviewer earns per completed review.
* ``multipliers`` - quality score, first-ship bonus, streaks, events.
* ``events`` - limited-time multipliers, loaded into the database on migrate.
* ``fraud`` - thresholds for the automatic fraud flags.
* ``modules`` - optional parts (shop, Slack, Airtable).

Everything is validated at boot; a bad file stops the process with every
problem listed, like a bad environment does.
"""

from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STAGES = ("fraud", "first_pass", "second_pass")
PASS_STAGES = ("first_pass", "second_pass")


@dataclass(frozen=True, slots=True)
class QualityMultiplier:
    enabled: bool = False
    min: float = 0.5
    max: float = 2.0
    default: float = 1.0


@dataclass(frozen=True, slots=True)
class FirstShipBonus:
    enabled: bool = False
    multiplier: float = 1.5


@dataclass(frozen=True, slots=True)
class StreakBonus:
    enabled: bool = False
    step: float = 0.1  # added per approved ship in a row
    max: float = 1.5


@dataclass(frozen=True, slots=True)
class Multipliers:
    quality: QualityMultiplier = field(default_factory=QualityMultiplier)
    first_ship: FirstShipBonus = field(default_factory=FirstShipBonus)
    streak: StreakBonus = field(default_factory=StreakBonus)
    events: bool = False


@dataclass(frozen=True, slots=True)
class EventSpec:
    name: str
    starts_at: dt.datetime
    ends_at: dt.datetime
    ship_multiplier: float = 1.0
    reviewer_multiplier: float = 1.0


@dataclass(frozen=True, slots=True)
class Reviews:
    mode: str = "ari"  # ari | own
    stages: tuple[str, ...] = STAGES
    # How long a claim holds before anyone may take it (the cap; the panel
    # also releases a claim as soon as its reviewer closes the tab).
    claim_minutes: int = 60
    # How long a reviewer's unsaved review is kept (on the server, so it follows
    # them to another device; 0 = not at all).
    draft_minutes: int = 24 * 60
    # Reviewers must have signed the current Hack Club NDA (NDA_API_BASE).
    require_nda: bool = False


@dataclass(frozen=True, slots=True)
class ReviewerPay:
    enabled: bool = False
    per_review: int = 0


@dataclass(frozen=True, slots=True)
class Fraud:
    max_hours_per_day: float = 14.0
    max_hours_per_source_file: float = 10.0
    flag_untrusted_hackatime: bool = True
    flag_shared_repos: bool = True


@dataclass(frozen=True, slots=True)
class Modules:
    shop: bool = True
    slack: bool = True
    airtable: bool = False


@dataclass(frozen=True, slots=True)
class Spec:
    reviews: Reviews = field(default_factory=Reviews)
    reviewer_pay: ReviewerPay = field(default_factory=ReviewerPay)
    multipliers: Multipliers = field(default_factory=Multipliers)
    events: tuple[EventSpec, ...] = ()
    fraud: Fraud = field(default_factory=Fraud)
    modules: Modules = field(default_factory=Modules)
    env: dict[str, str] = field(default_factory=dict)

    @property
    def own_reviews(self) -> bool:
        return self.reviews.mode == "own"


class SpecError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("ysws.json:\n  - " + "\n  - ".join(errors))
        self.errors = errors


def _num(errors, where, value, default, *, lo=None, hi=None, integer=False):
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int | float):
        errors.append(f"{where}: must be a number")
        return default
    if integer and not float(value).is_integer():
        errors.append(f"{where}: must be a whole number")
        return default
    if lo is not None and value < lo:
        errors.append(f"{where}: must be at least {lo}")
    if hi is not None and value > hi:
        errors.append(f"{where}: must be at most {hi}")
    return int(value) if integer else float(value)


def _bool(errors, where, value, default):
    if value is None:
        return default
    if not isinstance(value, bool):
        errors.append(f"{where}: must be true or false")
        return default
    return value


def _section(errors, data, key) -> dict:
    value = data.get(key) or {}
    if not isinstance(value, dict):
        errors.append(f"{key}: must be an object")
        return {}
    return value


def _when(errors, where, value) -> dt.datetime | None:
    try:
        parsed = dt.datetime.fromisoformat(str(value))
    except ValueError:
        errors.append(f"{where}: must be an ISO date-time like 2026-07-01T00:00:00Z")
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed


def parse_spec(data: dict[str, Any]) -> Spec:
    """Validate a decoded ``ysws.json``; raises ``SpecError`` listing every problem."""
    errors: list[str] = []
    if not isinstance(data, dict):
        raise SpecError(["the file must hold a JSON object"])

    r = _section(errors, data, "reviews")
    mode = r.get("mode", "ari")
    if mode not in ("ari", "own"):
        errors.append("reviews.mode: must be 'ari' or 'own'")
        mode = "ari"
    stages = r.get("stages", list(STAGES))
    if not isinstance(stages, list) or len(set(stages)) != len(stages):
        errors.append("reviews.stages: must be a list without repeats")
        stages = list(STAGES)
    unknown = [s for s in stages if s not in STAGES]
    if unknown:
        errors.append(f"reviews.stages: unknown stage(s) {', '.join(map(str, unknown))}")
        stages = [s for s in stages if s in STAGES]
    if mode == "own" and not all(s in stages for s in PASS_STAGES):
        errors.append("reviews.stages: own reviews need both first_pass and second_pass")
    reviews = Reviews(
        mode=mode,
        stages=tuple(stages),
        claim_minutes=_num(
            errors,
            "reviews.claim_minutes",
            r.get("claim_minutes"),
            60,
            lo=5,
            hi=14 * 24 * 60,
            integer=True,
        ),
        draft_minutes=_num(
            errors,
            "reviews.draft_minutes",
            r.get("draft_minutes"),
            24 * 60,
            lo=0,
            hi=30 * 24 * 60,
            integer=True,
        ),
        require_nda=_bool(errors, "reviews.require_nda", r.get("require_nda"), False),
    )

    p = _section(errors, data, "reviewer_pay")
    reviewer_pay = ReviewerPay(
        enabled=_bool(errors, "reviewer_pay.enabled", p.get("enabled"), False),
        per_review=_num(
            errors,
            "reviewer_pay.per_review",
            p.get("per_review"),
            0,
            lo=0,
            hi=100_000,
            integer=True,
        ),
    )

    m = _section(errors, data, "multipliers")
    q = m.get("quality") or {}
    f = m.get("first_ship") or {}
    s = m.get("streak") or {}
    quality = QualityMultiplier(
        enabled=_bool(errors, "multipliers.quality.enabled", q.get("enabled"), False),
        min=_num(errors, "multipliers.quality.min", q.get("min"), 0.5, lo=0, hi=10),
        max=_num(errors, "multipliers.quality.max", q.get("max"), 2.0, lo=0, hi=10),
        default=_num(errors, "multipliers.quality.default", q.get("default"), 1.0, lo=0, hi=10),
    )
    if quality.min > quality.max:
        errors.append("multipliers.quality: min can't be above max")
    elif not quality.min <= quality.default <= quality.max:
        errors.append("multipliers.quality.default: must be between min and max")
    multipliers = Multipliers(
        quality=quality,
        first_ship=FirstShipBonus(
            enabled=_bool(errors, "multipliers.first_ship.enabled", f.get("enabled"), False),
            multiplier=_num(
                errors, "multipliers.first_ship.multiplier", f.get("multiplier"), 1.5, lo=0, hi=10
            ),
        ),
        streak=StreakBonus(
            enabled=_bool(errors, "multipliers.streak.enabled", s.get("enabled"), False),
            step=_num(errors, "multipliers.streak.step", s.get("step"), 0.1, lo=0, hi=5),
            max=_num(errors, "multipliers.streak.max", s.get("max"), 1.5, lo=1, hi=10),
        ),
        events=_bool(errors, "multipliers.events", m.get("events"), False),
    )

    events: list[EventSpec] = []
    raw_events = data.get("events") or []
    if not isinstance(raw_events, list):
        errors.append("events: must be a list")
        raw_events = []
    for i, e in enumerate(raw_events):
        where = f"events[{i}]"
        if not isinstance(e, dict) or not str(e.get("name") or "").strip():
            errors.append(f"{where}: needs a name")
            continue
        starts = _when(errors, f"{where}.starts_at", e.get("starts_at"))
        ends = _when(errors, f"{where}.ends_at", e.get("ends_at"))
        if starts and ends and ends <= starts:
            errors.append(f"{where}: must end after it starts")
        if starts and ends:
            events.append(
                EventSpec(
                    name=str(e["name"]).strip()[:120],
                    starts_at=starts,
                    ends_at=ends,
                    ship_multiplier=_num(
                        errors,
                        f"{where}.ship_multiplier",
                        e.get("ship_multiplier"),
                        1.0,
                        lo=0,
                        hi=10,
                    ),
                    reviewer_multiplier=_num(
                        errors,
                        f"{where}.reviewer_multiplier",
                        e.get("reviewer_multiplier"),
                        1.0,
                        lo=0,
                        hi=10,
                    ),
                )
            )

    fr = _section(errors, data, "fraud")
    fraud = Fraud(
        max_hours_per_day=_num(
            errors, "fraud.max_hours_per_day", fr.get("max_hours_per_day"), 14.0, lo=1, hi=24
        ),
        max_hours_per_source_file=_num(
            errors,
            "fraud.max_hours_per_source_file",
            fr.get("max_hours_per_source_file"),
            10.0,
            lo=0.1,
            hi=1000,
        ),
        flag_untrusted_hackatime=_bool(
            errors, "fraud.flag_untrusted_hackatime", fr.get("flag_untrusted_hackatime"), True
        ),
        flag_shared_repos=_bool(
            errors, "fraud.flag_shared_repos", fr.get("flag_shared_repos"), True
        ),
    )

    mo = _section(errors, data, "modules")
    modules = Modules(
        shop=_bool(errors, "modules.shop", mo.get("shop"), True),
        slack=_bool(errors, "modules.slack", mo.get("slack"), True),
        airtable=_bool(errors, "modules.airtable", mo.get("airtable"), False),
    )

    env = _section(errors, data, "env")
    clean_env: dict[str, str] = {}
    for key, value in env.items():
        if not isinstance(key, str) or not key.replace("_", "").isalnum() or not key.isupper():
            errors.append(f"env: {key!r} isn't an environment variable name")
            continue
        if isinstance(value, list):
            value = ",".join(str(v) for v in value)
        elif isinstance(value, bool):
            value = "true" if value else "false"
        clean_env[key] = "" if value is None else str(value)

    if errors:
        raise SpecError(errors)
    return Spec(
        reviews=reviews,
        reviewer_pay=reviewer_pay,
        multipliers=multipliers,
        events=tuple(events),
        fraud=fraud,
        modules=modules,
        env=clean_env,
    )


def spec_env_defaults(spec: Spec) -> dict[str, str]:
    """Env defaults the spec implies on top of its own ``env`` block."""
    implied = {
        "REVIEW_BACKEND": "local" if spec.own_reviews else "external",
        "ENABLE_SHOP": "true" if spec.modules.shop else "false",
    }
    if not spec.modules.airtable:
        implied["AIRTABLE_SYNC_ENABLED"] = "false"
    return {**implied, **spec.env}


def load_spec(base_dir: Path) -> Spec:
    """Read ``ysws.json`` (or ``YSWS_SPEC``) and seed env defaults from it."""
    # The test suite runs against the defaults; tests set settings.YSWS
    # themselves (tests/test_spec_file.py checks the real file).
    if os.environ.get("DJANGO_SETTINGS_MODULE", "").endswith(".test"):
        return Spec()
    path = Path(os.environ.get("YSWS_SPEC") or base_dir / "ysws.json")
    if not path.exists():
        return Spec()
    try:
        data = json.loads(path.read_text())
    except ValueError as exc:
        raise SpecError([f"isn't valid JSON ({exc})"]) from None
    spec = parse_spec(data)
    for key, value in spec_env_defaults(spec).items():
        os.environ.setdefault(key, value)
    return spec
