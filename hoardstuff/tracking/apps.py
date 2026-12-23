from django.apps import AppConfig


class TrackingConfig(AppConfig):
    name = "hoardstuff.tracking"

    def ready(self):
        from . import syncing  # noqa: F401, registers its job
