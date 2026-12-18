"""Runtime waffle flags: registry defaults, DB rows, typo protection."""

from __future__ import annotations

import pytest
from django.core.management import call_command
from waffle import get_waffle_flag_model

from apps.common.flags import WAFFLE_FLAGS, flag_enabled


@pytest.mark.django_db
def test_missing_rows_fall_back_to_registry_defaults():
    assert flag_enabled("shop_open") is False
    assert flag_enabled("shop_open", default=True) is True


@pytest.mark.django_db
def test_database_row_wins_over_default():
    get_waffle_flag_model().objects.create(name="shop_open", everyone=True)
    assert flag_enabled("shop_open") is True


@pytest.mark.django_db
def test_sync_flags_is_idempotent_and_respects_runtime_state():
    call_command("sync_flags")
    assert get_waffle_flag_model().objects.count() == len(WAFFLE_FLAGS)

    flag = get_waffle_flag_model().objects.get(name="shop_open")
    assert flag.everyone is False, "registry defaults are applied on creation"
    flag.everyone = True
    flag.save()

    call_command("sync_flags")
    flag.refresh_from_db()
    assert flag.everyone is True, "sync must not undo a runtime flag flip"

    call_command("sync_flags", "--reset")
    flag.refresh_from_db()
    assert flag.everyone is False, "--reset restores the registry default"


def test_unknown_flag_name_is_a_programming_error():
    with pytest.raises(KeyError):
        flag_enabled("shop_oppen")
