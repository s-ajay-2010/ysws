"""Program-defined ship fields (``ship_fields`` in ysws.json).

Participants fill them in on their project; a required one must be answered
before the project ships. Values are stored in ``Project.extra``.
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator

TEXT_LIMITS = {"text": 200, "long_text": 5000, "url": 500}


def fields():
    return settings.YSWS.ship_fields


def clean_extra(data: Any, current: dict | None = None) -> dict:
    """Merge ``data`` into ``current`` after checking each value; raises ValueError
    with ``{key: message}``. ``None`` or "" clears an answer."""
    if not isinstance(data, dict):
        raise ValueError({"extra": "Must be an object of answers."})
    by_key = {f.key: f for f in fields()}
    out = {k: v for k, v in (current or {}).items() if k in by_key}
    errors: dict[str, str] = {}
    for key, value in data.items():
        field = by_key.get(key)
        if field is None:
            errors[key] = "This program doesn't ask that."
            continue
        if value is None or value == "":
            out.pop(key, None)
            continue
        try:
            out[key] = _clean(field, value)
        except ValueError as exc:
            errors[key] = str(exc)
    if errors:
        raise ValueError(errors)
    return out


def _clean(field, value):
    if field.type == "checkbox":
        if not isinstance(value, bool):
            raise ValueError("Must be true or false.")
        return value
    if field.type == "number":
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError("Must be a number.")
        if abs(value) > 1e9:
            raise ValueError("Too large.")
        return value
    if not isinstance(value, str):
        raise ValueError("Must be text.")
    value = value.strip()
    if field.type == "select":
        if value not in field.options:
            raise ValueError("Pick one of the choices.")
        return value
    limit = TEXT_LIMITS[field.type]
    if len(value) > limit:
        raise ValueError(f"At most {limit} characters.")
    if field.type == "url":
        try:
            URLValidator(schemes=["https", "http"])(value)
        except ValidationError:
            raise ValueError("Must be a link starting with https://.") from None
    return value


def missing(project) -> list[str]:
    """Required fields this project hasn't answered (a checkbox must be ticked)."""
    extra = project.extra or {}
    return [f.key for f in fields() if f.required and (extra.get(f.key) in (None, "", False))]


def describe(project) -> list[dict]:
    """The answers with their questions, for reviewers and Ari."""
    extra = project.extra or {}
    return [
        {"key": f.key, "label": f.label, "type": f.type, "value": extra.get(f.key)}
        for f in fields()
    ]


def public() -> list[dict]:
    """The questions, for a frontend to render."""
    return [
        {
            "key": f.key,
            "label": f.label,
            "type": f.type,
            "required": f.required,
            "help": f.help,
            "options": list(f.options),
        }
        for f in fields()
    ]
