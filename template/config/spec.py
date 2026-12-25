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
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STAGES = ("fraud", "first_pass", "second_pass")
PASS_STAGES = ("first_pass", "second_pass")
# Built-in stages: (label, kind). A "check" clears or rejects; a "review"
# approves (with hours and quality score), asks for changes or rejects.
BUILTIN_STAGES = {
    "fraud": ("Fraud check", "check"),
    "first_pass": ("First pass", "review"),
    "second_pass": ("Second pass", "review"),
}
STAGE_KINDS = ("check", "review")
MAX_STAGES = 8
FIELD_TYPES = ("text", "long_text", "url", "number", "checkbox", "select")
MAX_FIELDS = 20
BLOCK_TYPES = ("quality", "first_ship", "streak", "events", "bonus", "cap")
DEFAULT_BLOCKS = (
    {"type": "quality"},
    {"type": "first_ship"},
    {"type": "streak"},
    {"type": "events"},
)
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,30}$")


@dataclass(frozen=True, slots=True)
class StageSpec:
    key: str
    label: str
    kind: str = "review"  # check | review
    admins_only: bool = False


@dataclass(frozen=True, slots=True)
class ShipField:
    """An extra question participants answer when they ship."""

    key: str
    label: str
    type: str = "text"
    required: bool = False
    help: str = ""
    options: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PayoutBlock:
    """One step of a ship payout, applied in order to the running amount.

    quality / first_ship / streak / events multiply (using ``multipliers``);
    bonus adds ``amount`` (on every ship, or only a first ship); cap clamps to
    ``max``.
    """

    type: str
    amount: int = 0
    max: int = 0
    label: str = ""
    when: str = "always"  # bonus: always | first_ship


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
    stage_specs: tuple[StageSpec, ...] = tuple(StageSpec(k, *BUILTIN_STAGES[k]) for k in STAGES)
    # How long a claim holds before anyone may take it (the cap; the panel
    # also releases a claim as soon as its reviewer closes the tab).
    claim_minutes: int = 60
    # How long a reviewer's unsaved review is kept (on the server, so it follows
    # them to another device; 0 = not at all).
    draft_minutes: int = 24 * 60
    # Reviewers must have signed the current Hack Club NDA (NDA_API_BASE).
    require_nda: bool = False
    # The review team, as Slack IDs or emails: they get the reviewer flag when
    # they sign in. None = not listed (older ysws.json files).
    reviewers: tuple[str, ...] | None = None

    def stage(self, key: str) -> StageSpec | None:
        return next((s for s in self.stage_specs if s.key == key), None)

    def keys_of_kind(self, kind: str) -> tuple[str, ...]:
        return tuple(s.key for s in self.stage_specs if s.kind == kind)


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
    ship_fields: tuple[ShipField, ...] = ()
    payout_blocks: tuple[PayoutBlock, ...] = tuple(PayoutBlock(**b) for b in DEFAULT_BLOCKS)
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


def _text(value, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _parse_stages(errors, raw) -> list[StageSpec]:
    if not isinstance(raw, list) or not raw:
        errors.append("reviews.stages: must be a non-empty list")
        raw = list(STAGES)
    if len(raw) > MAX_STAGES:
        errors.append(f"reviews.stages: at most {MAX_STAGES} stages")
    out: list[StageSpec] = []
    for i, item in enumerate(raw[:MAX_STAGES]):
        where = f"reviews.stages[{i}]"
        if isinstance(item, str):
            if item not in BUILTIN_STAGES:
                errors.append(f"reviews.stages: unknown stage(s) {item}")
                continue
            out.append(StageSpec(item, *BUILTIN_STAGES[item]))
            continue
        if not isinstance(item, dict):
            errors.append(f"{where}: must be a stage name or an object")
            continue
        key = str(item.get("key") or "")
        if key in BUILTIN_STAGES:
            label, kind = BUILTIN_STAGES[key]
            out.append(StageSpec(key, _text(item.get("label"), 40) or label, kind))
            continue
        if not _KEY_RE.match(key):
            errors.append(f"{where}.key: lower-case letters, digits and _ (2-31 chars)")
            continue
        label = _text(item.get("label"), 40)
        if not label:
            errors.append(f"{where}.label: give the stage a name")
        kind = item.get("kind", "review")
        if kind not in STAGE_KINDS:
            errors.append(f"{where}.kind: must be 'check' or 'review'")
            kind = "review"
        admins_only = _bool(errors, f"{where}.admins_only", item.get("admins_only"), False)
        out.append(StageSpec(key, label or key, kind, admins_only))
    keys = [st.key for st in out]
    if len(set(keys)) != len(keys):
        errors.append("reviews.stages: must be a list without repeats")
    return out


def _parse_fields(errors, raw) -> tuple[ShipField, ...]:
    if not isinstance(raw, list):
        errors.append("ship_fields: must be a list")
        return ()
    if len(raw) > MAX_FIELDS:
        errors.append(f"ship_fields: at most {MAX_FIELDS} fields")
    out: list[ShipField] = []
    for i, item in enumerate(raw[:MAX_FIELDS]):
        where = f"ship_fields[{i}]"
        if not isinstance(item, dict):
            errors.append(f"{where}: must be an object")
            continue
        key = str(item.get("key") or "")
        if not _KEY_RE.match(key):
            errors.append(f"{where}.key: lower-case letters, digits and _ (2-31 chars)")
            continue
        label = _text(item.get("label"), 80)
        if not label:
            errors.append(f"{where}.label: give the field a question")
        ftype = item.get("type", "text")
        if ftype not in FIELD_TYPES:
            errors.append(f"{where}.type: one of {', '.join(FIELD_TYPES)}")
            ftype = "text"
        options: tuple[str, ...] = ()
        if ftype == "select":
            raw_options = item.get("options") or []
            if not isinstance(raw_options, list):
                raw_options = []
            options = tuple(dict.fromkeys(_text(o, 80) for o in raw_options if _text(o, 80)))
            if not 1 <= len(options) <= 30:
                errors.append(f"{where}.options: a dropdown needs 1 to 30 choices")
        out.append(
            ShipField(
                key=key,
                label=label or key,
                type=ftype,
                required=_bool(errors, f"{where}.required", item.get("required"), False),
                help=_text(item.get("help"), 200),
                options=options,
            )
        )
    keys = [f.key for f in out]
    if len(set(keys)) != len(keys):
        errors.append("ship_fields: two fields share a key")
    return tuple(out)


def _parse_blocks(errors, raw) -> tuple[PayoutBlock, ...]:
    if not isinstance(raw, list):
        errors.append("payouts.blocks: must be a list")
        raw = list(DEFAULT_BLOCKS)
    if len(raw) > 20:
        errors.append("payouts.blocks: at most 20 blocks")
    out: list[PayoutBlock] = []
    seen: set[str] = set()
    for i, item in enumerate(raw[:20]):
        where = f"payouts.blocks[{i}]"
        btype = item.get("type") if isinstance(item, dict) else None
        if btype not in BLOCK_TYPES:
            errors.append(f"{where}.type: one of {', '.join(BLOCK_TYPES)}")
            continue
        if btype in ("quality", "first_ship", "streak", "events"):
            if btype in seen:
                errors.append(f"{where}: {btype} can only appear once")
            seen.add(btype)
            out.append(PayoutBlock(btype))
        elif (
            btype in ("bonus", "cap") and item.get("amount" if btype == "bonus" else "max") is None
        ):
            errors.append(f"{where}.{'amount' if btype == 'bonus' else 'max'}: must be at least 1")
        elif btype == "bonus":
            when = item.get("when", "always")
            if when not in ("always", "first_ship"):
                errors.append(f"{where}.when: 'always' or 'first_ship'")
                when = "always"
            out.append(
                PayoutBlock(
                    "bonus",
                    amount=_num(
                        errors,
                        f"{where}.amount",
                        item.get("amount"),
                        0,
                        lo=1,
                        hi=100_000,
                        integer=True,
                    ),
                    label=_text(item.get("label"), 60) or "Bonus",
                    when=when,
                )
            )
        else:
            out.append(
                PayoutBlock(
                    "cap",
                    max=_num(
                        errors,
                        f"{where}.max",
                        item.get("max"),
                        0,
                        lo=1,
                        hi=10_000_000,
                        integer=True,
                    ),
                    label=_text(item.get("label"), 60) or "Payout cap",
                )
            )
    return tuple(out)


# A Slack user ID (shared with the reviewer NDA check).
SLACK_ID_RE = re.compile(r"^[UW][A-Z0-9]{2,30}$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _parse_reviewers(errors, value) -> tuple[str, ...] | None:
    """Slack IDs or emails, de-duplicated (emails compared lower-case)."""
    if value is None:
        return None
    if not isinstance(value, list):
        errors.append("reviews.reviewers: must be a list of Slack IDs or emails")
        return ()
    if len(value) > 1000:
        # Refuse oversized lists before any per-entry work.
        errors.append("reviews.reviewers: at most 500")
        return ()
    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = str(item).strip() if isinstance(item, str) else ""
        if _EMAIL.match(text):
            text = text.lower()
        elif not SLACK_ID_RE.match(text):
            errors.append(f"reviews.reviewers: {str(item)[:60]!r} isn't a Slack ID or an email")
            continue
        if text not in seen:
            seen.add(text)
            out.append(text)
    if len(out) > 500:
        errors.append("reviews.reviewers: at most 500")
    return tuple(out)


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
    stage_specs = _parse_stages(errors, r.get("stages", list(STAGES)))
    stages = [st.key for st in stage_specs]
    if mode == "own" and not all(k in stages for k in PASS_STAGES):
        errors.append("reviews.stages: own reviews need both first_pass and second_pass")
    reviewers = _parse_reviewers(errors, r.get("reviewers"))
    reviews = Reviews(
        reviewers=reviewers,
        mode=mode,
        stages=tuple(stages),
        stage_specs=tuple(stage_specs),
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
    needed = len(reviews.keys_of_kind("review"))
    if mode == "own" and reviewers is not None and len(reviewers) < needed:
        errors.append(
            f"reviews.reviewers: {needed} review stages need at least {needed} reviewers "
            f"(each review stage is done by a different person); {len(reviewers)} listed"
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

    ship_fields = _parse_fields(errors, data.get("ship_fields") or [])
    payouts = _section(errors, data, "payouts")
    payout_blocks = _parse_blocks(errors, payouts.get("blocks", list(DEFAULT_BLOCKS)))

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
        ship_fields=ship_fields,
        payout_blocks=payout_blocks,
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
