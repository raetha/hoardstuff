from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from hoardstuff.together import Model


class Kind(models.TextChoices):
    """What people can get an email about. Each says it to the person who chooses."""

    ASKED = "asked", _("Someone asks to borrow something of yours")
    LENT = "lent", _("Someone answers when you ask to borrow something, or notes that you have something of theirs")
    BACK = "back", _("Something you borrowed should go back in two days, or is late")
    LATE = "late", _("Something you lent out is late")
    GROUPS = "groups", _("Someone asks you to join a family, or adds you to a group")
    WANTED = "wanted", _("Someone asks for a type of collection that this server doesn't have yet")

    @classmethod
    def for_(cls, user) -> list[Kind]:
        """Those that this person can get."""
        return [kind for kind in cls if kind != cls.WANTED or user.is_staff]


class Muted(Model):
    """A kind of email that someone doesn't want. Without a row they get it, also a kind that is new."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="muted")
    kind = models.CharField(max_length=10)  # a Kind

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "kind"], name="muted_once")]
