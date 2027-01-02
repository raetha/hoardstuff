import zlib
from dataclasses import fields
from types import SimpleNamespace
from urllib.parse import urlsplit

from django.conf import settings
from django.db import models, transaction
from django.db.models import Q
from django.urls import reverse
from django.utils.functional import cached_property

from hoardstuff.groups.models import Group
from hoardstuff.inventory import covers, features, looks, old_pictures
from hoardstuff.inventory.models import CollectionType
from hoardstuff.lists.models import NamedList
from hoardstuff.lookup import Candidate
from hoardstuff.together import Model

SIGNS = {"USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "INR": "₹", "KRW": "₩", "CAD": "CA$", "AUD": "A$"}


class WishListQuerySet(models.QuerySet):
    def visible_to(self, user):
        """The wish lists *user* made or was given, themselves or through a group."""
        given = WishListMembership.objects.filter(Q(user=user) | Q(group__people__user=user)).values("list_id")
        return self.filter(Q(owner=user) | Q(pk__in=given))


class WishList(NamedList):
    """What one person would like to have. Kept apart from collections, so nothing here counts as owned."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="wish_lists")
    gifts = models.BooleanField("let others mark what they will give", default=True)

    objects = WishListQuerySet.as_manager()

    @property
    def href(self) -> str:
        if self.public:
            return reverse("public_wishes", args=[self.public_token])
        return reverse("wish_list", args=[self.pk])


class WishListMembership(Model):
    """One person or one group a wish list is shared with. They can look, and mark gifts."""

    list = models.ForeignKey(WishList, models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, null=True, related_name="+")
    group = models.ForeignKey(Group, models.CASCADE, null=True, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["list", "user"], name="one_wish_list_membership_each"),
            models.UniqueConstraint(fields=["list", "group"], name="one_wish_list_membership_per_group"),
        ]


class KeptWishes(models.Manager):
    """Without what someone removed, which waits for a while in case they want it back."""

    def get_queryset(self):
        return super().get_queryset().filter(dropped_at=None)


class Wish(Model):
    """One thing someone would like. It has what drawing a cover needs of an Item, and isn't one."""

    MOST = 99

    list = models.ForeignKey(WishList, models.CASCADE, related_name="wishes")
    type = models.ForeignKey(CollectionType, models.SET_NULL, null=True, blank=True, related_name="+")
    title = models.CharField(max_length=300)
    maker = models.CharField("made by", max_length=300, blank=True)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    identifier = models.CharField("barcode or number", max_length=60, blank=True)
    note = models.TextField(max_length=1000, blank=True)
    count = models.PositiveSmallIntegerField("how many", default=1)
    most_wanted = models.BooleanField(default=False)
    found = models.JSONField(default=dict, blank=True)  # the Candidate it came from, for when it is bought
    cover = models.CharField(max_length=40, blank=True)
    cover_color = models.CharField(max_length=7, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)
    got_at = models.DateTimeField(null=True, blank=True)
    # When to ask the source for its picture and last details. Empty once they are here: see arriving.py.
    ask_at = models.DateTimeField(null=True, blank=True, editable=False, db_index=True)
    ask_tries = models.PositiveSmallIntegerField(default=0, editable=False)
    dropped_at = models.DateTimeField(null=True, editable=False, db_index=True)  # removed, but it can still come back

    objects = KeptWishes()
    everything = models.Manager()

    class Meta:
        ordering = ["-most_wanted", "-pk"]

    def __str__(self):
        return self.title

    @cached_property
    def candidate(self) -> Candidate | None:
        known = {field.name for field in fields(Candidate)}  # a later version may have dropped one
        return Candidate(**{key: value for key, value in self.found.items() if key in known}) if self.found else None

    @property
    def summary(self) -> str:
        """Which edition it is, so that nobody buys another."""
        return self.candidate.summary if self.candidate else ""

    # What looks.py and the cover and spine templates read.

    inside = 0

    @property
    def called(self) -> str:
        return self.title

    @property
    def cover_words(self) -> str:
        """What its spine or cover is called for a screen reader, which can't see a picture."""
        return ", ".join(filter(None, (self.title, self.maker)))

    spine_words = cover_words

    @property
    def collection(self):
        kind = self.type or SimpleNamespace(shape="box", lookup="", has=features.of("", "box"), usual_view="shelf")
        return SimpleNamespace(type=kind, usual_view=kind.usual_view)

    def open_value(self, key: str):
        return self.found.get("data", {}).get(key)

    @property
    def seed(self) -> int:
        return zlib.crc32(f"{self.title}|{self.maker}".lower().encode())

    @cached_property
    def look(self) -> looks.Look:
        return looks.of(self)

    @property
    def href(self) -> str:
        return f"{self.list.href}#wish-{self.pk}"

    def _cover_href(self, size: str) -> str:
        name = self.cover.replace(".jpg", f"{size}.jpg")
        if self.list.public:
            return reverse("public_wish_cover", args=[self.list.public_token, self.pk, name])
        return reverse("wish_cover", args=[self.list_id, self.pk, name])

    @property
    def small_cover_href(self) -> str:
        return self._cover_href("-s")

    @property
    def page_cover_href(self) -> str:
        return self._cover_href("-m")

    @property
    def gift_href(self) -> str:
        if self.list.public:
            return reverse("public_gift", args=[self.list.public_token, self.pk])
        return reverse("wish_gift", args=[self.list_id, self.pk])

    def show(self, picture) -> None:
        """Gives it this picture, or none, in place of the one it had. The caller saves the wish."""
        if self.cover:
            old_pictures.keep(self.cover, person=self.list.owner)
        self.cover, self.cover_color = (covers.keep(picture)[0], covers.spine_color(picture)) if picture else ("", "")

    def remove_picture(self) -> None:
        if name := self.cover:
            transaction.on_commit(lambda: covers.remove(name))


class WishLink(Model):
    """Where to buy it: a page that its owner chose."""

    wish = models.ForeignKey(Wish, models.CASCADE, related_name="links")
    url = models.URLField(max_length=1000)
    shop = models.CharField(max_length=80, blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True)  # empty for a price that someone typed
    priced_at = models.DateTimeField(null=True, blank=True)
    asked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]

    @property
    def name(self) -> str:
        return self.shop or (urlsplit(self.url).hostname or "").removeprefix("www.")

    @property
    def amount(self) -> str:
        """The price as the shop gave it. One that was typed is in the server's own currency."""
        if self.currency in SIGNS:
            return f"{SIGNS[self.currency]}{self.price}"
        return f"{self.price} {self.currency}".strip()


class Gift(Model):
    """Someone means to give one of these. The list's owner is never shown any: see views.py."""

    wish = models.ForeignKey(Wish, models.CASCADE, related_name="gifts")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, null=True, related_name="+")
    # For someone without an account: their browser's session has it too, so that they can change their mind.
    key = models.CharField(max_length=32, blank=True)
    name = models.CharField(max_length=60, blank=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]
