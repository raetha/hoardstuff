from django.apps import AppConfig


class BundlesConfig(AppConfig):
    name = "hoardstuff.bundles"

    def ready(self):
        from . import learning  # noqa: F401, it registers its job
