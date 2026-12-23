import re
import zlib

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import models
from django.db.models import Q
from django.utils.functional import cached_property

from . import identifiers, looks


class CollectionType(models.Model):
    """What kind of thing a collection holds, and which details each thing has."""

    class Shape(models.TextChoices):
        BOOK = "book", "Upright, like a book"
        CASE = "case", "Upright, like a film case"
        SLEEVE = "sleeve", "Square and thin, like a record"
        BOX = "box", "Boxed, like a board game"

    class Lookup(models.TextChoices):
        BOOKS = "books", "Books"
        SCREEN = "screen", "Films and TV"
        MUSIC = "music", "Music"
        BOARDGAMES = "boardgames", "Board games"
        BARCODE = "barcode", "Any product with a barcode"
        NONE = "none", "Nothing, I fill it in by hand"

    slug = models.SlugField(max_length=60, unique=True)
    name = models.CharField(max_length=60)
    noun = models.CharField("one of them is a", max_length=30)
    maker_label = models.CharField("who made it", max_length=30, blank=True)
    shape = models.CharField(max_length=10, choices=Shape, default=Shape.BOX)
    lookup = models.CharField(max_length=12, choices=Lookup, default=Lookup.NONE)
    # [{key, label, kind: text|long|number|choice|date, options?, unit?, filter?}]
    fields = models.JSONField(default=list)
    builtin = models.BooleanField(default=False)
    family_on = models.BooleanField("collected by the whole family", default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ["-builtin", "name"]

    def __str__(self):
        return self.name

    @property
    def one(self) -> str:
        """The noun with its article, as in "Add an album"."""
        return f"{'an' if self.noun[:1].lower() in 'aeiou' else 'a'} {self.noun}"

    def can_edit(self, user) -> bool:
        return not self.builtin and (user.is_staff or self.created_by_id == user.pk)

    @cached_property
    def filter_field(self) -> dict | None:
        """The choice field a collection can be narrowed by."""
        choices = [f for f in self.fields if f["kind"] == "choice"]
        return next((f for f in choices if f.get("filter")), choices[0] if choices else None)


class PersonalType(models.Model):
    """What one person changed about a type for themselves."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="personal_types")
    type = models.ForeignKey(CollectionType, models.CASCADE, related_name="personal_to")
    on = models.BooleanField(null=True)  # empty follows the family: see collecting.types_for
    # Fields added to the type for this person's own collections. Same shape as CollectionType.fields.
    fields = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "type"], name="one_personal_type_each")]


class CollectionQuerySet(models.QuerySet):
    def visible_to(self, user):
        """The collections *user* owns or has been given."""
        shared = Membership.objects.filter(user=user).values("collection_id")
        return self.filter(Q(owner=user) | Q(pk__in=shared))


class Collection(models.Model):
    name = models.CharField(max_length=80)
    type = models.ForeignKey(CollectionType, models.PROTECT, related_name="collections")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="collections")
    wall = models.CharField(max_length=12, choices=looks.WALL_CHOICES, default="plum")
    created_at = models.DateTimeField(auto_now_add=True)

    objects = CollectionQuerySet.as_manager()

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name

    @cached_property
    def fields(self) -> list[dict]:
        """The type's fields, then the ones the owner added for their own collections."""
        extra = PersonalType.objects.filter(user=self.owner_id, type=self.type_id).first()
        return [*self.type.fields, *(extra.fields if extra else [])]

    @cached_property
    def people(self) -> list:
        """Everyone who may own something in here: who can see it now, and who still has things in it."""
        members = Membership.objects.filter(collection=self).values("user_id")
        owners = Item.objects.filter(collection=self, owner__isnull=False).order_by().values("owner_id")
        found = Q(pk=self.owner_id) | Q(pk__in=members) | Q(pk__in=owners)
        return list(get_user_model().objects.filter(found).order_by("name", "pk"))

    def role_of(self, user) -> str | None:
        """owner, editor, viewer, or None for someone who can't see it."""
        if self.owner_id == user.pk:
            return "owner"
        return next((m.role for m in self.memberships.all() if m.user_id == user.pk), None)


class Membership(models.Model):
    class Role(models.TextChoices):
        VIEWER = "viewer", "Can look"
        EDITOR = "editor", "Can add and change things"

    collection = models.ForeignKey(Collection, models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=6, choices=Role, default=Role.VIEWER)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["collection", "user"], name="one_membership_each")]


class Item(models.Model):
    class Condition(models.TextChoices):
        NEW = "new", "New"
        FINE = "fine", "Like new"
        GOOD = "good", "Good"
        WORN = "worn", "Worn"
        DAMAGED = "damaged", "Damaged"

    collection = models.ForeignKey(Collection, models.CASCADE, related_name="items")
    title = models.CharField(max_length=300)
    maker = models.CharField(max_length=300, blank=True)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    identifier = models.CharField("barcode or number", max_length=60, blank=True, db_index=True)
    data = models.JSONField(default=dict, blank=True)  # the collection's fields, by key

    # Empty when it belongs to everyone who shares the collection.
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, related_name="owned_items"
    )
    condition = models.CharField(max_length=8, choices=Condition, blank=True)
    location = models.CharField("where it is", max_length=120, blank=True)
    copies = models.PositiveSmallIntegerField(default=1)
    acquired_on = models.DateField("got it on", null=True, blank=True)
    price = models.DecimalField("paid", max_digits=10, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)

    cover = models.CharField(max_length=100, blank=True)
    cover_color = models.CharField(max_length=7, blank=True)
    source = models.CharField(max_length=30, blank=True)
    source_id = models.CharField(max_length=80, blank=True)
    source_url = models.URLField(max_length=500, blank=True)

    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, related_name="+")
    added_at = models.DateTimeField(auto_now_add=True)
    changed_at = models.DateTimeField(auto_now=True)

    # Kept by save(), so sorting and searching work the same on every database.
    sort_title = models.CharField(max_length=300, editable=False)
    search_text = models.TextField(editable=False)

    class Meta:
        ordering = ["sort_title", "pk"]
        indexes = [
            models.Index(fields=["collection", "sort_title"]),
            models.Index(fields=["collection", "-added_at"]),
        ]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        self.identifier = identifiers.tidy(self.identifier)
        self.sort_title = re.sub(r"^(the|an?)\s+(?=\S)", "", self.title.strip().lower())[:300]
        parts = [self.title, self.maker, self.year, self.identifier, self.location, self.notes, *self.data.values()]
        self.search_text = "\n".join(str(p) for p in parts if p not in (None, "")).lower()
        super().save(*args, **kwargs)

    @property
    def seed(self) -> int:
        """A number that stays with this title, for the looks picked from it."""
        return zlib.crc32(f"{self.title}|{self.maker}".lower().encode())

    @cached_property
    def look(self) -> looks.Look:
        return looks.of(self)

    @property
    def small_cover(self) -> str:
        return self.cover.replace(".jpg", "-s.jpg")

    @property
    def kind_value(self) -> str:
        """Its value for the field its collection is filtered by."""
        field = self.collection.type.filter_field
        return self.data.get(field["key"], "") if field else ""

    @property
    def details(self) -> list[dict]:
        """The collection's fields that have a value, ready to show."""
        shown = []
        for field in self.collection.fields:
            value = self.data.get(field["key"])
            if value not in (None, ""):
                shown.append({**field, "value": value, "lines": str(value).splitlines()})
        return shown
