import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


def enable_rls(apps, schema_editor):
    # Like 0003: hidden from Supabase's Data API (RLS on, no policies).
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute('ALTER TABLE "forge_draft" ENABLE ROW LEVEL SECURITY')


class Migration(migrations.Migration):
    dependencies = [("forge", "0004_analysisuse")]

    operations = [
        migrations.CreateModel(
            name="Draft",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("blueprint", models.JSONField(default=dict)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "account",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="draft",
                        to="forge.account",
                    ),
                ),
            ],
        ),
        migrations.RunPython(enable_rls, migrations.RunPython.noop),
    ]
