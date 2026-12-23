from django.apps import AppConfig
from django.db import transaction
from django.db.models.signals import post_delete, post_migrate


def sync_builtin_types(sender, using, **kwargs):
    from .builtin_types import BUILTIN_TYPES
    from .models import CollectionType

    for spec in BUILTIN_TYPES:
        CollectionType.objects.using(using).update_or_create(
            slug=spec["slug"], defaults={**spec, "builtin": True, "created_by": None}
        )


def remove_files(sender, instance, **kwargs):
    from . import covers

    transaction.on_commit(lambda: covers.remove(instance.name))


class InventoryConfig(AppConfig):
    name = "hoardstuff.inventory"

    def ready(self):
        from . import refresh, removing, series, values  # noqa: F401, they register their jobs

        post_migrate.connect(sync_builtin_types, sender=self)
        post_delete.connect(remove_files, sender=self.get_model("Picture"))
