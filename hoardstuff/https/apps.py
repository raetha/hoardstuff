from django.apps import AppConfig


class HttpsConfig(AppConfig):
    name = "hoardstuff.https"

    def ready(self):
        from . import lets_encrypt  # noqa: F401, its job starts with the app
