from django.apps import AppConfig
from django.db import transaction
from django.db.models.signals import post_delete


def without(sender, instance, using, **kwargs):
    """A picture went. When its thing goes too, there is nothing left to settle."""
    from . import keeping

    item = instance.item_id
    transaction.on_commit(lambda: keeping.settle([item]), using=using)


class SeeingConfig(AppConfig):
    name = "hoardstuff.seeing"

    def ready(self):
        from . import looking  # noqa: F401, its job starts with the app

        post_delete.connect(without, sender="inventory.Picture")
