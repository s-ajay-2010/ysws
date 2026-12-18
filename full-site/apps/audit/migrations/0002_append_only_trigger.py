"""Append-only guard at the database level.

PostgreSQL gets a trigger that rejects ``UPDATE``/``DELETE`` on the audit table,
so even a raw ``psql`` session (or a future bug that bypasses the model) cannot
rewrite history. SQLite skips it: the model and queryset already refuse, and
SQLite is only ever used for local unit tests.
"""

from __future__ import annotations

from django.db import migrations


def _create_function_sql() -> str:
    return (
        "CREATE OR REPLACE FUNCTION audit_event_append_only() RETURNS trigger AS $$\n"
        "BEGIN\n"
        "    RAISE EXCEPTION 'audit events are append-only (%% blocked)', TG_OP;\n"
        "END;\n"
        "$$ LANGUAGE plpgsql;"
    )


_CREATE_TRIGGER_SQL = """
CREATE TRIGGER audit_event_no_rewrite
BEFORE UPDATE OR DELETE ON audit_auditevent
FOR EACH ROW EXECUTE FUNCTION audit_event_append_only();
"""

_DROP_TRIGGER_SQL = (
    "DROP TRIGGER IF EXISTS audit_event_no_rewrite ON audit_auditevent;"
)
_DROP_FUNCTION_SQL = "DROP FUNCTION IF EXISTS audit_event_append_only();"


def forwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(_create_function_sql())
    schema_editor.execute(_CREATE_TRIGGER_SQL)


def backwards(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(_DROP_TRIGGER_SQL)
    schema_editor.execute(_DROP_FUNCTION_SQL)


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial")]

    operations = [migrations.RunPython(forwards, backwards)]
