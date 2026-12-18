"""Shared fixtures: clean cache, user factory."""

from __future__ import annotations

import itertools

import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _clear_cache():
    # LocMemCache is process-wide; without this, rate limits and cached
    # discovery documents would leak between tests.
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def make_user(db):
    counter = itertools.count(1)

    def _make_user(
        *,
        role: str = "user",
        display_name: str = "",
        email: str | None = None,
        is_banned: bool = False,
        is_active: bool = True,
        **extra,
    ):
        number = next(counter)
        if email is None:
            email = f"user{number}@example.com"
        if not display_name:
            display_name = f"Test User {number}"
        if role == "admin":
            extra.setdefault("is_staff", True)
        return get_user_model().objects.create_user(
            f"hca-user-{number}",
            email=email,
            display_name=display_name,
            role=role,
            is_banned=is_banned,
            is_active=is_active,
            **extra,
        )

    return _make_user
