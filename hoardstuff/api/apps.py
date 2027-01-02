from django.apps import AppConfig


class ApiConfig(AppConfig):
    name = "hoardstuff.api"

    def ready(self):
        from . import oauth, once  # noqa: F401, their jobs start with the app
