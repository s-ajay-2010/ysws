from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.integrations.airtable import sync_users


class Command(BaseCommand):
    help = "Sync local data to Airtable (no-op unless AIRTABLE_SYNC_ENABLED)."

    def handle(self, *args, **options):
        count = sync_users()
        self.stdout.write(self.style.SUCCESS(f"Synced {count} users to Airtable."))
