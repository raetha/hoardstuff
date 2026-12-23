from django.apps import AppConfig
from django.db import transaction
from django.db.models.signals import post_delete


def let_go(sender, instance, using, **kwargs):
    from . import keeping

    keeping.let_go(instance.file_id, using)


def remove_content(sender, instance, using, **kwargs):
    from . import keeping

    transaction.on_commit(lambda: keeping.remove(instance.name), using=using)


class FilesConfig(AppConfig):
    name = "hoardstuff.files"

    def ready(self):
        post_delete.connect(let_go, sender=self.get_model("Attachment"))
        post_delete.connect(remove_content, sender=self.get_model("StoredFile"))
