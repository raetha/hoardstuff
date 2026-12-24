from django.apps import AppConfig
from django.db.models.signals import post_delete


def remove_files(sender, instance, **kwargs):
    instance.remove_picture()


class WishesConfig(AppConfig):
    name = "hoardstuff.wishes"

    def ready(self):
        from . import arriving, prices  # noqa: F401, registers their jobs

        post_delete.connect(remove_files, sender=self.get_model("Wish"))
