"""Runtime (waffle) flags.

Each flag has a registry entry with a safe default and a description, so:

* the code never spells a flag name twice,
* ``manage.py sync_flags`` can create the rows with sane defaults,
* a missing row falls back to the registry default instead of exploding.

Waffle rows are admin-toggleable at runtime; changes must be audit logged
(phase 2 wires the audit trail).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from waffle import get_waffle_flag_model


@dataclass(frozen=True, slots=True)
class WaffleFlagSpec:
    name: str
    default: bool
    description: str


WAFFLE_FLAGS: dict[str, WaffleFlagSpec] = {
    spec.name: spec
    for spec in (
        WaffleFlagSpec(
            "shop_open",
            False,
            "Open the currency shop to users. ENABLE_SHOP is the static master switch.",
        ),
    )
}

# Convenience accessors used across apps.
SHOP_OPEN = "shop_open"


def flag_enabled(
    name: str,
    *,
    request: Any | None = None,
    default: bool | None = None,
) -> bool:
    """Return the current value of a registered waffle flag.

    A missing database row (or a flag that cannot decide for this request)
    falls back to the registry default, so bootstrapping never depends on
    someone having run a management command first.
    """
    try:
        spec = WAFFLE_FLAGS[name]
    except KeyError as exc:  # programming error, not a runtime condition
        raise KeyError(f"Unregistered waffle flag {name!r}") from exc

    fallback = spec.default if default is None else default
    model = get_waffle_flag_model()
    try:
        flag = model.objects.get(name=name)
    except model.DoesNotExist:
        return fallback

    # Without a request waffle cannot evaluate users/groups/percent rollouts,
    # so only the explicit everyone switch counts.
    if request is None:
        return fallback if flag.everyone is None else bool(flag.everyone)

    active = flag.is_active(request)
    return fallback if active is None else bool(active)
