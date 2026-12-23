from django.apps import AppConfig


class BackupsConfig(AppConfig):
    name = "hoardstuff.backups"

    def ready(self):
        from . import schedule  # noqa: F401, its job starts with the app
