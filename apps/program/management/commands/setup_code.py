"""Print a one-time code that opens the setup console before any admin exists."""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.program.services import admin_exists, new_setup_code


class Command(BaseCommand):
    help = "Make a one-time code for /app/setup (only while no admin account exists)."

    def handle(self, *args, **options):
        if admin_exists():
            raise CommandError(
                "An admin already exists: sign in as them and open /app/setup instead."
            )
        code = new_setup_code()
        self.stdout.write(
            "Setup code (valid until the first admin is claimed): " + self.style.SUCCESS(code)
        )
        self.stdout.write("Open /app/setup on this site and enter it.")
