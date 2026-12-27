from django.apps import AppConfig


class MarketConfig(AppConfig):
    name = "hoardstuff.market"

    def ready(self):
        from . import updates  # noqa: F401, it registers its job
