"""The two tables that hold everything a plugin keeps, such as a deck and the cards in it. So backups, exports,
deleting an account and moving to another database cover it all, also while the plugin isn't there.

Learned is another matter: what a plugin's job found out somewhere, which is about nobody here."""

from django.conf import settings
from django.db import models
from django.db.models import F
from django.urls import reverse
from django.utils.html import conditional_escape, format_html

from hoardstuff.inventory.models import HERE, Collection, Item, Place
from hoardstuff.together import Model

from . import kinds


class Bundle(Model):
    """One thing that a plugin keeps for a collection: a deck, or a coin book. Who sees the collection sees it."""

    LONGEST = 120

    collection = models.ForeignKey(Collection, models.CASCADE, related_name="bundles")
    plugin = models.SlugField(max_length=30)
    kind = models.SlugField(max_length=30)  # a plugin can keep things of several kinds
    # Whose it is. Without anyone, it belongs to whoever manages the collection.
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, null=True, blank=True, related_name="bundles")
    name = models.CharField(max_length=LONGEST)
    # Where it is itself. As with a thing's place, only places.Places knows who may see it.
    place = models.ForeignKey(Place, models.SET_NULL, null=True, blank=True, related_name="bundles")
    data = models.JSONField(default=dict, blank=True)  # what the plugin says of it: Kind.clean goes over it first
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "pk"]
        indexes = [models.Index(fields=["collection", "plugin", "kind"], name="bundles_of_a_collection")]

    def __str__(self):
        return kinds.of(self).called(self)

    @property
    def words(self) -> kinds.Words | None:
        return kinds.of(self).words

    @property
    def href(self) -> str:
        """Its own page, which its plugin has."""
        return reverse("plugin_page", args=[self.collection_id, self.plugin, f"{self.pk}/"])

    @property
    def as_place(self) -> str:
        """Where something in it is, with a link: "In the deck Goblins"."""
        link = format_html('<a href="{}">{}</a>', self.href, self)
        return format_html(conditional_escape(self.words.inside).replace("%(name)s", "{}"), link)

    def says(self, name: str) -> str:
        """A text in its data, or nothing."""
        found = self.data.get(name)
        return found if isinstance(found, str) else ""


class InsideQuerySet(models.QuerySet):
    def here(self):
        """Without things that were removed or moved to another collection, whose rows stay so that they are back when
        that is undone, and without what a plugin keeps that isn't there."""
        kept = {f"item__{name}": value for name, value in HERE.items()}
        return self.filter(
            **kept, item__collection=F("bundle__collection"), bundle__plugin__in=[kind.plugin for kind in kinds.every()]
        )


class Inside(Model):
    """Some of the copies of one thing, in one part of a bundle. Ask keeping.py how many are where, since the rows can
    say more than there are."""

    bundle = models.ForeignKey(Bundle, models.CASCADE, related_name="inside")
    item = models.ForeignKey(Item, models.CASCADE, related_name="inside_of")
    part = models.SlugField(max_length=20, blank=True)  # such as the sideboard of a deck
    count = models.PositiveSmallIntegerField(default=1)
    added_at = models.DateTimeField(auto_now_add=True)

    objects = InsideQuerySet.as_manager()

    class Meta:
        ordering = ["added_at", "pk"]
        constraints = [models.UniqueConstraint(fields=["bundle", "item", "part"], name="once_in_a_part_of_a_bundle")]


class Learned(Model):
    """What a job of a plugin found out, such as when a writer was born. Only learning.py reads and writes it. It can be
    asked again, so it is in no export, and it goes by itself after a while."""

    plugin = models.SlugField(max_length=30)
    kind = models.SlugField(max_length=30)
    key = models.CharField(max_length=200)  # what it is about, by the letters and digits of its name
    data = models.JSONField(default=dict, blank=True)  # empty when there was nothing to find
    learned_at = models.DateTimeField()
    until = models.DateTimeField(db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["plugin", "kind", "key"], name="learned_once")]
