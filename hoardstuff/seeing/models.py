from django.db import models

from hoardstuff.together import Model

FINE = 32767  # the numbers are kept as whole ones of two bytes, this times as large


class Look(Model):
    """What the model made of one picture. Its numbers are kept, so that a change to the words needs no new look."""

    picture = models.OneToOneField("inventory.Picture", models.CASCADE, primary_key=True, related_name="look")
    model = models.CharField(max_length=40)
    numbers = models.BinaryField(blank=True)  # empty when the picture couldn't be read
    judged = models.CharField(max_length=8, blank=True)  # the version of the words that these are from
    words = models.JSONField(default=list)


class Keywords(Model):
    """The words for one thing, from all its pictures together. Everyone who sees its pictures may see them."""

    item = models.OneToOneField("inventory.Item", models.CASCADE, primary_key=True, related_name="keywords")
    words = models.TextField(blank=True)  # as |Flowers|Sea|, which every database can search
    dropped = models.JSONField(default=list)  # those that someone took away

    @staticmethod
    def joined(words) -> str:
        return f"|{'|'.join(words)}|" if words else ""

    @staticmethod
    def split(text: str) -> tuple[str, ...]:
        return tuple(text.strip("|").split("|")) if text else ()

    @property
    def listed(self) -> tuple[str, ...]:
        return self.split(self.words)
