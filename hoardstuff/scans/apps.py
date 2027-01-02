from django.apps import AppConfig
from django.db import transaction
from django.db.models.signals import post_delete


def remove_photo(sender, instance, **kwargs):
    from hoardstuff.inventory import covers

    if name := instance.photo:
        transaction.on_commit(lambda: covers.remove(name))


class ScansConfig(AppConfig):
    name = "hoardstuff.scans"

    def ready(self):
        from . import waiting  # noqa: F401, its job starts with the app

        post_delete.connect(remove_photo, sender=self.get_model("Scan"))
