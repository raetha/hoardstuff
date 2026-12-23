from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class Group(models.Model):
    """People to share with in one go. Being in a group shares nothing by itself."""

    class Kind(models.TextChoices):
        # A family decides together what it collects, and its managers can change
        # everything in the collections it adds to. Friends each look after their own things.
        FAMILY = "family", _("A family or household")
        FRIENDS = "friends", _("Friends, a club or anyone else")

    name = models.CharField(max_length=60)
    kind = models.CharField("who they are", max_length=8, choices=Kind, default=Kind.FAMILY)
    types = models.ManyToManyField("inventory.CollectionType", related_name="+", blank=True)  # what a family collects

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name

    @property
    def is_family(self) -> bool:
        return self.kind == self.Kind.FAMILY


class GroupMember(models.Model):
    group = models.ForeignKey(Group, models.CASCADE, related_name="people")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="group_memberships")
    manager = models.BooleanField(default=False)

    class Meta:
        ordering = ["user__name", "pk"]
        constraints = [models.UniqueConstraint(fields=["group", "user"], name="once_in_a_group")]


class Invitation(models.Model):
    """Someone who was asked to join a family and hasn't said yes yet. Until then nothing about them changes: in a
    family they would share where their things are, so nobody else decides that for them."""

    group = models.ForeignKey(Group, models.CASCADE, related_name="invitations")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="invitations")
    asked_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, related_name="+")

    class Meta:
        ordering = ["user__name", "pk"]
        constraints = [models.UniqueConstraint(fields=["group", "user"], name="asked_once_for_a_group")]
