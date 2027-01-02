from django.apps import AppConfig


class ApiConfig(AppConfig):
    name = "hoardstuff.api"

    def ready(self):
        from . import once  # noqa: F401, its job starts with the app
