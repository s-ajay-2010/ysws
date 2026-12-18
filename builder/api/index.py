"""Vercel entry point: the builder's Django app as one Python function.

``vercel.json`` sends /api/* here; the built site (web/dist) is served by
Vercel's CDN. On a cold start the database is migrated first, under a
Postgres advisory lock so parallel cold starts don't race
(``BUILDER_AUTO_MIGRATE=0`` turns that off).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "builder_site.settings")

import django

django.setup()


def _migrate() -> None:
    from django.core.management import call_command
    from django.db import connection

    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(727274)")
            try:
                call_command("migrate", interactive=False, verbosity=0)
            finally:
                cursor.execute("SELECT pg_advisory_unlock(727274)")
    else:
        call_command("migrate", interactive=False, verbosity=0)


if os.environ.get("BUILDER_AUTO_MIGRATE", "1") == "1":
    _migrate()

from builder_site.wsgi import application

app = application
