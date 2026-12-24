from django.apps import AppConfig


class NoticesConfig(AppConfig):
    name = "hoardstuff.notices"

    def ready(self):
        from . import reminding  # noqa: F401, it registers its job
