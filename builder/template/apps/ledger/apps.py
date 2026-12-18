from django.apps import AppConfig


class LedgerConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.ledger"

    def ready(self) -> None:
        from django.db.models.signals import post_migrate

        from apps.ledger.events import load_spec_events

        post_migrate.connect(load_spec_events, sender=self, dispatch_uid="ledger-spec-events")
