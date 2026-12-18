"""Project eligibility check engine.

Every YSWS has its own idea of what an on-topic project is: "only Java", "a
game in any language", "Rust plus at least 5 source files", "anything at all".
This module turns that idea into configuration instead of code.

The built-in rules are all optional and are read from settings (see
``config/flags.py``):

* **language share** - ``LANG_REQUIRED`` lists the languages that count as
  on-topic; together they must make up at least ``LANG_MIN_RATIO`` of the code.
  Empty means any language is fine.
* **capped languages** - ``LANG_CAPPED`` lists languages that may appear but only
  up to ``LANG_CAPPED_MAX_RATIO`` (e.g. Kotlin in a Java program).
* **source files** - at least ``MIN_SOURCE_FILES`` files whose name ends with one
  of ``SOURCE_EXTENSIONS`` (only when the repository file list is available).
* **minimum time** - at least ``MIN_SHIP_HOURS`` of Hackatime time on the
  project's linked Hackatime projects (only when that time is known).

Programs with rules that can't be written as settings add their own checks with
``PROJECT_CHECKS``: dotted paths to callables taking a :class:`CheckInput` and
returning a list of human-readable reasons the project fails (empty = ok).

The engine is a pure function: language data in, verdict out. It never touches
the network or the database, so each policy is testable on its own. Callers map
the verdict onto a project state:

* ``pass``          - every rule passed: eligible to ship
* ``fail``          - a rule failed: ``needs_checkpoint``
* ``inconclusive``  - a language rule is configured but there is no language
                      data: ``in_review``, a reviewer decides
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from apps.program.conf import live


class CheckStatus(StrEnum):
    PASSED = "pass"
    FAIL = "fail"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True, slots=True)
class CheckRules:
    """The built-in rules. The defaults accept any project."""

    required_languages: tuple[str, ...] = ()
    min_ratio: float = 0.0
    capped_languages: tuple[str, ...] = ()
    capped_max_ratio: float = 1.0
    source_extensions: tuple[str, ...] = ()
    min_source_files: int = 0
    min_hours: float = 0.0
    ignore_langs: tuple[str, ...] = ()

    @property
    def uses_languages(self) -> bool:
        return bool(self.required_languages and self.min_ratio > 0) or bool(
            self.capped_languages and self.capped_max_ratio < 1.0
        )

    @classmethod
    def from_settings(cls) -> CheckRules:
        from django.conf import settings

        return cls(
            required_languages=tuple(live.LANG_REQUIRED),
            min_ratio=live.LANG_MIN_RATIO,
            capped_languages=tuple(live.LANG_CAPPED),
            capped_max_ratio=live.LANG_CAPPED_MAX_RATIO,
            source_extensions=tuple(live.SOURCE_EXTENSIONS),
            min_source_files=live.MIN_SOURCE_FILES,
            min_hours=live.MIN_SHIP_HOURS,
            ignore_langs=tuple(settings.IGNORE_LANGS),
        )


@dataclass(frozen=True, slots=True)
class CheckInput:
    """Everything a check may look at. ``project`` is the model instance, or
    ``None`` when the engine is called on raw data (as the tests do)."""

    languages: Mapping[str, float | int] = field(default_factory=dict)
    file_paths: Sequence[str] | None = None
    total_seconds: int | None = None
    project: Any = None


@dataclass(frozen=True, slots=True)
class CheckResult:
    status: CheckStatus
    reasons: list[str] = field(default_factory=list)
    metrics: dict[str, float | int] = field(default_factory=dict)


ExtraCheck = Callable[[CheckInput], Iterable[str]]


def _norm(names: Iterable[str]) -> set[str]:
    return {str(name).strip().lower() for name in names if str(name).strip()}


def _weights(languages: Mapping[str, float | int] | None, ignored: set[str]) -> dict[str, float]:
    """Normalise ``{language: amount}`` to lower-case names and positive floats."""
    weights: dict[str, float] = {}
    for name, amount in (languages or {}).items():
        key = str(name).strip().lower()
        if not key or key in ignored:
            continue
        try:
            value = float(amount)
        except (TypeError, ValueError):
            continue
        weights[key] = weights.get(key, 0.0) + max(value, 0.0)
    return weights


def _label(names: Iterable[str]) -> str:
    return "/".join(sorted(names)) or "on-topic languages"


def evaluate(
    data: CheckInput,
    rules: CheckRules,
    extra_checks: Sequence[ExtraCheck] = (),
) -> CheckResult:
    """Decide whether a project meets the program's rules.

    ``data.languages`` maps a language name to a quantity (bytes or seconds);
    only the ratios matter, so either unit works.
    """
    weights = _weights(data.languages, _norm(rules.ignore_langs))
    required = _norm(rules.required_languages)
    capped = _norm(rules.capped_languages)

    total = sum(weights.values())
    on_topic = sum(v for k, v in weights.items() if k in required)
    capped_amount = sum(v for k, v in weights.items() if k in capped)

    metrics: dict[str, float | int] = {
        "total": total,
        "language_ratio": on_topic / total if total else 0.0,
        "capped_ratio": capped_amount / total if total else 0.0,
    }
    extensions = tuple(ext.lower() for ext in rules.source_extensions if ext)
    if data.file_paths is not None:
        paths = list(data.file_paths)
        metrics["total_files"] = len(paths)
        if extensions:
            metrics["source_files"] = sum(1 for p in paths if str(p).lower().endswith(extensions))

    reasons: list[str] = []
    inconclusive = False

    if rules.uses_languages:
        if total <= 0:
            inconclusive = True
        else:
            if required and rules.min_ratio > 0 and on_topic / total < rules.min_ratio:
                reasons.append(
                    f"{_label(rules.required_languages)} is {on_topic / total:.1%} of the code; "
                    f"{rules.min_ratio:.0%} is required"
                )
            if capped and capped_amount / total > rules.capped_max_ratio:
                reasons.append(
                    f"{_label(rules.capped_languages)} is {capped_amount / total:.1%} of the code; "
                    f"at most {rules.capped_max_ratio:.0%} allowed"
                )

    source_files = metrics.get("source_files")
    if rules.min_source_files and isinstance(source_files, int):
        if source_files < rules.min_source_files:
            reasons.append(
                f"only {source_files} source files ({', '.join(extensions)}) found "
                f"(minimum {rules.min_source_files})"
            )

    if rules.min_hours and data.total_seconds is not None:
        if data.total_seconds < rules.min_hours * 3600:
            reasons.append(
                f"{data.total_seconds / 3600:.1f} hours logged; "
                f"at least {rules.min_hours:g} are required"
            )

    for check in extra_checks:
        reasons.extend(str(reason) for reason in (check(data) or ()))

    if reasons:
        return CheckResult(CheckStatus.FAIL, reasons, metrics)
    if inconclusive:
        return CheckResult(CheckStatus.INCONCLUSIVE, ["no language data available"], metrics)
    return CheckResult(CheckStatus.PASSED, [], metrics)


def load_extra_checks(paths: Iterable[str]) -> list[ExtraCheck]:
    """Import the ``PROJECT_CHECKS`` callables. A bad path fails loudly at boot."""
    from django.utils.module_loading import import_string

    return [import_string(path) for path in paths]
