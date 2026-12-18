"""Phase 8: idempotent seed command."""

from __future__ import annotations

import pytest
from django.core.management import call_command

from apps.accounts.models import User, UserRole
from apps.ledger.models import LedgerEntry
from apps.shop.models import ShopItem

pytestmark = pytest.mark.django_db


def test_seed_creates_dataset():
    call_command("seed")

    assert User.objects.filter(hca_id="seed-user-1").exists()
    assert User.objects.filter(hca_id="seed-reviewer-1").exists()
    assert User.objects.filter(hca_id="seed-admin-1").exists()

    user = User.objects.get(hca_id="seed-user-1")
    assert user.role == UserRole.USER
    assert user.is_eligible is True
    assert LedgerEntry.objects.filter(user=user, kind=LedgerEntry.Kind.SHIP).exists()

    assert ShopItem.objects.filter(name="Seed Sticker Pack").exists()


def test_seed_is_idempotent():
    call_command("seed")
    user_count = User.objects.count()
    item_count = ShopItem.objects.count()
    ledger_count = LedgerEntry.objects.count()

    call_command("seed")

    assert User.objects.count() == user_count
    assert ShopItem.objects.count() == item_count
    assert LedgerEntry.objects.count() == ledger_count


def test_seed_admin_is_staff_and_superuser():
    call_command("seed")
    admin = User.objects.get(hca_id="seed-admin-1")
    assert admin.is_staff is True
    assert admin.is_superuser is True
    assert admin.role == UserRole.ADMIN
