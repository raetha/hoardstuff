from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse

from hoardstuff.groups.models import Group
from hoardstuff.inventory import looks
from hoardstuff.inventory.models import Item

FAVORITES = "Favorites"


class ThingListQuerySet(models.QuerySet):
    def visible_to(self, user):
        """The lists *user* made or was given, themselves or through a group."""
        given = ListMembership.objects.filter(Q(user=user) | Q(group__people__user=user)).values("list_id")
        return self.filter(Q(owner=user) | Q(pk__in=given))


class ThingList(models.Model):
    """Things that one person put together, from any collection they can see. A tag is a list too.

    What is in it says nothing about who may see it: always ask showing.Showing for the things of a list."""

    LONGEST = 60

    name = models.CharField(max_length=LONGEST)
    note = models.TextField("what it's about", max_length=2000, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="lists")
    # True for the one that the heart on a thing's page fills. Empty for others, since each NULL counts as different.
    favorites = models.BooleanField(null=True, editable=False)
    wall = models.CharField(max_length=12, choices=looks.WALL_CHOICES, default="slate")
    # Whoever has this may look without an account. Empty when there is no public link.
    public_token = models.CharField(max_length=43, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ThingListQuerySet.as_manager()
    # Set on a list opened through its public link.
    public = False

    class Meta:
        ordering = ["name", "pk"]
        constraints = [models.UniqueConstraint(fields=["owner", "favorites"], name="one_favorites_each")]

    def __str__(self):
        return self.name

    @property
    def shared_with(self) -> list:
        return [share.group or share.user for share in self.memberships.all()]

    @property
    def href(self) -> str:
        return reverse("public_list", args=[self.public_token]) if self.public else reverse("list", args=[self.pk])

    def href_of(self, item) -> str:
        """The page of a thing for someone who can only see it here."""
        if self.public:
            return reverse("public_list_item", args=[self.public_token, item.pk])
        return reverse("list_item", args=[self.pk, item.pk])

    def cover_href_of(self, item, name: str) -> str:
        if self.public:
            return reverse("public_list_cover", args=[self.public_token, item.pk, name])
        return reverse("list_cover", args=[self.pk, item.pk, name])


class ListEntry(models.Model):
    """One thing in one list."""

    list = models.ForeignKey(ThingList, models.CASCADE, related_name="entries")
    item = models.ForeignKey(Item, models.CASCADE, related_name="list_entries")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["list", "item"], name="once_in_a_list")]


class ListMembership(models.Model):
    """One person or one group a list is shared with. They can look, and nothing else."""

    list = models.ForeignKey(ThingList, models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, null=True, related_name="+")
    group = models.ForeignKey(Group, models.CASCADE, null=True, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["list", "user"], name="one_list_membership_each"),
            models.UniqueConstraint(fields=["list", "group"], name="one_list_membership_per_group"),
        ]
