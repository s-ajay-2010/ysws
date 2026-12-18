from django.apps import AppConfig


class ProgramConfigApp(AppConfig):
    name = "apps.program"
    label = "program"
    verbose_name = "Program setup"

    def ready(self) -> None:
        from apps.program import signals  # noqa: F401
