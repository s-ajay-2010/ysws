"""Turn on row-level security for the builder's tables on Postgres.

On Supabase the ``public`` schema is exposed through its Data API. These tables
are only for this app (which connects as their owner, so RLS doesn't limit it);
with RLS on and no policies, the API's ``anon`` / ``authenticated`` roles can't
read or write a single row.
"""

from django.db import migrations

TABLES = (
    "forge_account",
    "forge_generation",
    "django_session",
    "django_migrations",
    "django_content_type",
)


def enable(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for table in TABLES:
        schema_editor.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')


def disable(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    for table in TABLES:
        schema_editor.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')


class Migration(migrations.Migration):
    dependencies = [
        ("forge", "0002_account_picture"),
        ("sessions", "0001_initial"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(enable, disable)]
