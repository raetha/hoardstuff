from django.apps import AppConfig
from django.db import transaction
from django.db.models.signals import post_delete, post_migrate


def sync_builtin_types(sender, using, **kwargs):
    from . import builtin_types

    builtin_types.save(using)


def remove_files(sender, instance, **kwargs):
    from . import covers

    transaction.on_commit(lambda: covers.remove(instance.name))


def remove_old(sender, instance, **kwargs):
    if not instance.name.startswith("-"):  # something has it again
        remove_files(sender, instance)


def remove_spine(sender, instance, **kwargs):
    from . import covers

    if name := instance.spine:
        transaction.on_commit(lambda: covers.remove(name))


class InventoryConfig(AppConfig):
    name = "hoardstuff.inventory"

    def ready(self):
        from hoardstuff.plugins import fetched, working  # noqa: F401, the same

        from . import (  # noqa: F401, they register their jobs
            additions,
            history,
            refresh,
            removing,
            series,
            spines,
            values,
        )  # fmt: skip

        post_migrate.connect(sync_builtin_types, sender=self)
        post_delete.connect(remove_files, sender=self.get_model("Picture"))
        post_delete.connect(remove_old, sender=self.get_model("OldPicture"))
        post_delete.connect(remove_spine, sender=self.get_model("Item"))
