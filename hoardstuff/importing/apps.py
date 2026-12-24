from django.apps import AppConfig


class ImportingConfig(AppConfig):
    name = "hoardstuff.importing"

    def ready(self):
        from . import bringing_back, filling, models  # noqa: F401, they register their jobs
