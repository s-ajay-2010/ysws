"""Typed environment reading with aggregated failure reporting.

Every value that comes from the process environment passes through :class:`Env`.
Parsing never raises immediately: invalid or missing values are collected on
``Env.errors`` so a misconfigured deployment dies once, with the complete list,
instead of discovering problems one restart at a time.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from datetime import date as _date

from django.core.exceptions import ImproperlyConfigured

_TRUE = frozenset({"1", "true", "t", "yes", "y", "on"})
_FALSE = frozenset({"0", "false", "f", "no", "n", "off"})


class Env:
    """Reads and validates environment variables, accumulating errors."""

    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        self._environ: Mapping[str, str] = environ if environ is not None else os.environ
        self.errors: list[str] = []

    # -- helpers ---------------------------------------------------------
    def _raw(self, name: str) -> str | None:
        value = self._environ.get(name)
        if value is None:
            return None
        value = value.strip()
        return value or None

    def _error(self, name: str, message: str) -> None:
        self.errors.append(f"{name}: {message}")

    # -- public API ------------------------------------------------------
    def str(self, name: str, default: str | None = None, *, required: bool = False) -> str | None:
        value = self._raw(name)
        if value is None:
            if required:
                self._error(name, "is required but was not set")
            return default
        return value

    def bool(self, name: str, default: bool = False) -> bool:
        value = self._raw(name)
        if value is None:
            return default
        lowered = value.lower()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
        self._error(name, f"expected a boolean, got {value!r}")
        return default

    def int(
        self,
        name: str,
        default: int | None = None,
        *,
        minimum: int | None = None,
        maximum: int | None = None,
    ) -> int | None:
        value = self._raw(name)
        if value is None:
            if default is not None and minimum is not None and default < minimum:
                self._error(name, f"default {default} is below the minimum {minimum}")
            return default
        try:
            parsed = int(value)
        except ValueError:
            self._error(name, f"expected an integer, got {value!r}")
            return default
        if minimum is not None and parsed < minimum:
            self._error(name, f"must be >= {minimum}, got {parsed}")
            return default
        if maximum is not None and parsed > maximum:
            self._error(name, f"must be <= {maximum}, got {parsed}")
            return default
        return parsed

    def float(
        self,
        name: str,
        default: float | None = None,
        *,
        minimum: float | None = None,
        maximum: float | None = None,
    ) -> float | None:
        value = self._raw(name)
        if value is None:
            return default
        try:
            parsed = float(value)
        except ValueError:
            self._error(name, f"expected a number, got {value!r}")
            return default
        if minimum is not None and parsed < minimum:
            self._error(name, f"must be >= {minimum}, got {parsed}")
            return default
        if maximum is not None and parsed > maximum:
            self._error(name, f"must be <= {maximum}, got {parsed}")
            return default
        return parsed

    def choice(self, name: str, choices: Sequence[str], default: str) -> str:
        value = self._raw(name)
        if value is None:
            return default
        lowered = value.lower()
        if lowered not in choices:
            self._error(name, f"must be one of {', '.join(choices)}; got {value!r}")
            return default
        return lowered

    def date(self, name: str, default: _date | None = None) -> _date | None:
        """An ISO 8601 calendar date (``YYYY-MM-DD``)."""
        value = self._raw(name)
        if value is None:
            return default
        try:
            return _date.fromisoformat(value)
        except ValueError:
            self._error(name, f"expected a date like 2026-12-01, got {value!r}")
            return default

    def list(self, name: str, default: Sequence[str] = ()) -> list[str]:
        value = self._raw(name)
        if value is None:
            return list(default)
        return [part.strip() for part in value.split(",") if part.strip()]

    # -- reporting -------------------------------------------------------
    def fail_if_errors(self, context: str = "environment") -> None:
        if not self.errors:
            return
        problems = "\n".join(f"  - {error}" for error in self.errors)
        raise ImproperlyConfigured(f"Invalid {context} configuration:\n{problems}")
