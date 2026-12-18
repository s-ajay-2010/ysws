"""Create or update the waffle flag rows from the registry.

Idempotent: safe to run on every deploy.

Waffle stores a flag's state on the ``everyone`` switch (there is no per-row
``default`` column), so a registry default of ``True`` is created as
``everyone=True``. Existing rows are left alone unless ``--reset`` is passed,
because flipping a live flag is an ops decision the audit log has to see.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand
from waffle import get_waffle_flag_model

from apps.common.flags import WAFFLE_FLAGS


class Command(BaseCommand):
    help = "Create missing waffle flags from the registry (optionally reset them)."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Force existing flags back to the registry default state.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        model = get_waffle_flag_model()
        created = updated = 0
        for name, spec in WAFFLE_FLAGS.items():
            flag, was_created = model.objects.get_or_create(
                name=name,
                defaults={"everyone": spec.default},
            )
            if was_created:
                created += 1
                self.stdout.write(f"created  {name} (everyone={spec.default})")
            elif options["reset"] and flag.everyone != spec.default:
                flag.everyone = spec.default
                flag.save(update_fields=["everyone"])
                updated += 1
                self.stdout.write(f"reset    {name} (everyone={spec.default})")

        self.stdout.write(self.style.SUCCESS(f"sync_flags: {created} created, {updated} reset"))
