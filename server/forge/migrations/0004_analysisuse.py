import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


def enable_rls(apps, schema_editor):
    # Like 0003: hidden from Supabase's Data API (RLS on, no policies).
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute('ALTER TABLE "forge_analysisuse" ENABLE ROW LEVEL SECURITY')


class Migration(migrations.Migration):
    dependencies = [("forge", "0003_row_level_security")]

    operations = [
        migrations.CreateModel(
            name="AnalysisUse",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(db_index=True, default=django.utils.timezone.now),
                ),
                (
                    "account",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="analyses",
                        to="forge.account",
                    ),
                ),
            ],
        ),
        migrations.RunPython(enable_rls, migrations.RunPython.noop),
    ]
