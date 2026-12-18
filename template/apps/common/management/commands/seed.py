from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.accounts.models import User, UserRole
from apps.ledger.models import LedgerEntry
from apps.shop.models import ShopItem


class Command(BaseCommand):
    help = "Seed a small local dataset (idempotent)."

    @transaction.atomic
    def handle(self, *args, **options):
        user, _ = User.objects.get_or_create(
            hca_id="seed-user-1",
            defaults={
                "email": "seed@example.com",
                "display_name": "Seed User",
                "role": UserRole.USER,
                "is_eligible": True,
            },
        )
        reviewer, _ = User.objects.get_or_create(
            hca_id="seed-reviewer-1",
            defaults={
                "email": "reviewer@example.com",
                "display_name": "Seed Reviewer",
                "role": UserRole.USER,
                "is_reviewer": True,
                "is_eligible": True,
            },
        )
        admin, _ = User.objects.get_or_create(
            hca_id="seed-admin-1",
            defaults={
                "email": "admin@example.com",
                "display_name": "Seed Admin",
                "role": UserRole.ADMIN,
                "is_staff": True,
                "is_superuser": True,
            },
        )

        if not LedgerEntry.objects.filter(user=user).exists():
            LedgerEntry.objects.create(
                user=user,
                kind=LedgerEntry.Kind.SHIP,
                amount=100,
                seconds=100 * 720,
                reason="seed grant",
                idempotency_key="seed:grant:1",
            )

        item, _ = ShopItem.objects.get_or_create(
            name="Seed Sticker Pack",
            defaults={"price": 30, "stock": 10, "is_active": True},
        )

        self.stdout.write(
            self.style.SUCCESS(f"Seeded users={user.pk},{reviewer.pk},{admin.pk} item={item.pk}")
        )
