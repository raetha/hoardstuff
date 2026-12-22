from django.apps import AppConfig
from django.db.models.signals import post_migrate


def sync_builtin_types(sender, using, **kwargs):
    from .builtin_types import BUILTIN_TYPES
    from .models import CollectionType

    for spec in BUILTIN_TYPES:
        CollectionType.objects.using(using).update_or_create(
            slug=spec["slug"], defaults={**spec, "builtin": True, "created_by": None}
        )


class InventoryConfig(AppConfig):
    name = "hoardstuff.inventory"

    def ready(self):
        post_migrate.connect(sync_builtin_types, sender=self)
