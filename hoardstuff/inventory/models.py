import re
import secrets
import unicodedata
import zlib

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _

from hoardstuff import clock, kept, packages
from hoardstuff.groups.looking_after import acts_for
from hoardstuff.groups.models import Group, GroupMember
from hoardstuff.plugins import running
from hoardstuff.together import Model

from . import features, identifiers, looks, seasons, wording


def _plain(text: str) -> str:
    """Only its letters and digits, so "J. R. R." and "J.R.R." are one."""
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(letter for letter in text if letter.isalnum())


def _without_article(name: str) -> str:
    return re.sub(r"^(the|an?)\s+(?=\S)", "", name.strip().lower())


class CollectionType(Model):
    """What kind of thing a collection holds, and which details each thing has."""

    class Shape(models.TextChoices):
        BOOK = "book", _("Upright, like a book")
        CASE = "case", _("Upright, like a film case")
        SLEEVE = "sleeve", _("Square and thin, like a record")
        BOX = "box", _("Boxed, like a board game")
        CARD = "card", _("Flat, like a trading card")
        COIN = "coin", _("Small and round, like a coin")
        STAMP = "stamp", _("Tiny and flat, like a stamp")
        OBJECT = "object", _("Any other shape, known by its picture")

    class View(models.TextChoices):
        """The ways to look at a collection that it can open in."""

        SHELF = "shelf", _("Shelf")
        COVERS = "covers", _("Covers")
        ALBUM = "album", _("Album")
        LIST = "list", _("List")

    class Lookup(models.TextChoices):
        BOOKS = "books", _("Books")
        SCREEN = "screen", _("Films and TV")
        MUSIC = "music", _("Music")
        BOARDGAMES = "boardgames", _("Board games")
        VIDEOGAMES = "videogames", _("Video games")
        COMICS = "comics", _("Comics")
        LEGO = "lego", _("LEGO sets")
        CARDS = "cards", _("Collectible card games")
        # Nothing looks these up. Their name says which fields a list can fill, and what may know their price.
        SPORTSCARDS = "sportscards", _("Sports cards, by hand")
        COINS = "coins", _("Coins and banknotes, by hand")
        STAMPS = "stamps", _("Stamps, by hand")
        ART = "art", _("Art, by hand")
        JEWELRY = "jewelry", _("Jewelry, by hand")
        BARCODE = "barcode", _("Any product with a barcode")
        NONE = "none", _("Nothing, I fill it in by hand")

    BY_HAND = (Lookup.SPORTSCARDS, Lookup.COINS, Lookup.STAMPS, Lookup.ART, Lookup.JEWELRY)

    slug = models.SlugField(max_length=60, unique=True)
    name = models.CharField(max_length=60)
    noun = models.CharField("one of them is a", max_length=30)
    maker_label = models.CharField("who made it", max_length=30, blank=True)
    shape = models.CharField(max_length=10, choices=Shape, default=Shape.BOX)
    lookup = models.CharField(max_length=12, choices=Lookup, default=Lookup.NONE)
    signable = models.BooleanField("people collect signed ones", default=False)
    # [{key, label, kind: text|long|number|choice|date|list, options?, unit?, private?, filter?, column?}]
    fields = models.JSONField(default=list)
    view = models.CharField(max_length=6, choices=View, blank=True)  # empty for what suits its shape
    sections = models.CharField(max_length=100, blank=True)  # what it is divided by, if anything: see sections.py
    # What the things are called that belong with another one, such as "Expansions". Empty when there are none.
    additions = models.CharField(max_length=40, blank=True)
    builtin = models.BooleanField(default=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True)
    offered = models.BooleanField(default=True)  # for new collections: see collecting.py

    class Meta:
        ordering = ["-builtin", "name"]

    def __str__(self):
        return self.name

    @property
    def has(self) -> features.Features:
        """What HoardStuff can do for these: see features.py."""
        return features.of(self.lookup, self.shape)

    @property
    def plugins(self) -> dict[str, dict]:
        """The plugins for it, by the name of each, with what its package tells them."""
        return packages.plugins_of_type(self)

    @property
    def camera(self):
        """The plugin that knows these things by their picture, if any."""
        return running.camera_of(self.plugins)

    @property
    def one(self) -> str:
        """The noun with its article, as in "Add an album"."""
        return wording.one(self)

    @property
    def series_label(self) -> str:
        """What a series of these is called, in English: `wording.said` translates it. Cards come in sets."""
        return wording.SET if self.builtin and self.has.has_sets else wording.SERIES

    @property
    def usual_view(self) -> str:
        """How a collection of these opens. What has no spine is known by its front."""
        return self.view or (self.View.ALBUM if self.has.flat else self.View.SHELF)

    @property
    def by_hand(self) -> bool:
        """Whether there is nowhere to look one up."""
        if self.lookup in self.Lookup.values:
            return self.lookup in (self.Lookup.NONE, *self.BY_HAND)
        from hoardstuff import lookup

        return not lookup.knows(self.lookup)  # a name that a package made up: a service may have come with it

    def can_edit(self, user) -> bool:
        return not self.builtin and (user.is_staff or self.created_by_id == user.pk)

    @cached_property
    def filter_field(self) -> dict | None:
        """The choice field a collection can be narrowed by. Everyone who sees one is shown it, so never a private
        field."""
        choices = [f for f in self.fields if f["kind"] == "choice" and not f.get("private")]
        return next((f for f in choices if f.get("filter")), choices[0] if choices else None)


class PersonalType(Model):
    """What one person changed about a type for themselves."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="personal_types")
    type = models.ForeignKey(CollectionType, models.CASCADE, related_name="personal_to")
    # Fields added to the type for this person's own collections. Same shape as CollectionType.fields.
    fields = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "type"], name="one_personal_type_each")]


@kept.until_changed(most=200)
def _shared_with(user: int) -> list[int]:
    """The numbers of the collections someone has been given."""
    shares = Membership.objects.values_list("collection_id", flat=True)
    groups = GroupMember.objects.filter(user=user).values("group_id")
    return list(shares.filter(user=user).union(shares.filter(group__in=groups)))


class CollectionQuerySet(models.QuerySet):
    def visible_to(self, user):
        """The collections *user* owns or has been given, themselves or through a group.

        To find things in them, fetch their numbers first and ask for those. With this inside the query for the
        things, PostgreSQL and MariaDB read every thing on the server."""
        return self.filter(Q(owner=user) | Q(pk__in=_shared_with(user.pk)))

    def with_people(self):
        """Fetches everything role_of and the names on a page need."""
        return self.select_related("type", "owner").prefetch_related(
            "memberships__user", "memberships__group__people__user"
        )


class ShelvesManager(models.Manager.from_queryset(CollectionQuerySet)):
    """The collections that aren't in the bin."""

    def get_queryset(self):
        return super().get_queryset().filter(binned_at=None)


class Collection(Model):
    name = models.CharField(max_length=80)
    type = models.ForeignKey(CollectionType, models.PROTECT, related_name="collections")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="collections")
    wall = models.CharField(max_length=12, choices=looks.WALL_CHOICES, default="plum")
    # What its owner chose in place of what the type says. "-" is for no sections.
    view = models.CharField(max_length=6, choices=CollectionType.View, blank=True)
    sections = models.CharField(max_length=100, blank=True)
    # Whose a thing is when it has no owner of its own: everyone's here, or else the collection's owner's.
    joint = models.BooleanField("belongs to everyone who shares it", default=False)
    # Nobody may ask to borrow what is in it. Its owner can still note a loan.
    not_for_lending = models.BooleanField(default=False)
    # Whoever has this may look without an account. Empty when there is no public link.
    public_token = models.CharField(max_length=43, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    binned_at = models.DateTimeField(null=True, blank=True, db_index=True)  # empty unless it is in the bin
    binned_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, related_name="+")

    objects = ShelvesManager()
    everything = CollectionQuerySet.as_manager()  # also what is in the bin: see removing.py
    # Set on a collection opened through its public link.
    public = False

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name

    @cached_property
    def fields(self) -> list[dict]:
        """The type's fields, then the ones the owner added for their own collections."""
        if self.public:
            return [field for field in self.type.fields if not field.get("private")]
        extra = PersonalType.objects.filter(user=self.owner_id, type=self.type_id).first()
        return [*self.type.fields, *(extra.fields if extra else [])]

    @cached_property
    def roles(self) -> dict:
        """What everyone it is shared with may do, by person. The most anything gives them counts."""
        found = {}
        for share in self.memberships.all():
            for person, role in share.reach():
                found[person] = max(found.get(person, role), role, key=Membership.Role.values.index)
        found.pop(self.owner, None)
        return found

    @cached_property
    def people(self) -> list:
        """Everyone who may own something in here: who adds to it, and who still has things in it."""
        found = {self.owner} | {person for person, role in self.roles.items() if self.joint or role in ADDS}
        owners = Item.objects.filter(collection=self, owner__isnull=False).order_by().values("owner_id")
        found |= set(get_user_model().objects.filter(pk__in=owners))
        return sorted(found, key=lambda person: (str(person).lower(), person.pk))

    @property
    def usual_view(self) -> str:
        """How it opens until someone picks a view."""
        return self.view or self.type.usual_view

    @property
    def shared_with(self) -> list:
        return [share.group or share.user for share in self.memberships.all()]

    def is_seen_by(self, user) -> bool:
        """The rule of visible_to, for one that is at hand and isn't in the bin."""
        return self.owner_id == user.pk or self.pk in _shared_with(user.pk)

    def role_of(self, user) -> str | None:
        """owner, manager, member, viewer, or None for someone who can't see it."""
        return "owner" if self.owner_id == user.pk else self.roles.get(user)


class Membership(Model):
    """One person or one group a collection is shared with."""

    class Role(models.TextChoices):  # from least to most
        VIEWER = "viewer", _("Can look")
        MEMBER = "member", _("Can add things, and change their own")
        MANAGER = "manager", _("Can change everything")

    collection = models.ForeignKey(Collection, models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, null=True, related_name="memberships")
    group = models.ForeignKey("groups.Group", models.CASCADE, null=True, related_name="collections")
    role = models.CharField(max_length=7, choices=Role, default=Role.VIEWER)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["collection", "user"], name="one_membership_each"),
            models.UniqueConstraint(fields=["collection", "group"], name="one_membership_per_group"),
        ]

    def reach(self) -> list[tuple]:
        """Each person this lets in, and what they may do."""
        if not self.group:
            return [(self.user, self.role)]
        # Whoever manages a family manages what the family adds to, but not what it was only shown.
        lifts = self.group.is_family and self.role == self.Role.MEMBER
        return [(m.user, self.Role.MANAGER if lifts and m.manager else self.role) for m in self.group.people.all()]


def new_code() -> str:
    """What a label from here says. It isn't the number of a place or thing, so that a label never opens another one
    after a server started over."""
    return "".join(secrets.choice(Place.LETTERS) for _each in range(Place.CODE))


class PlaceQuerySet(models.QuerySet):
    def visible_to(self, user):
        """Someone's own places, and those of the families they are in now. Nobody else's, whatever is shared."""
        families = Group.objects.filter(kind=Group.Kind.FAMILY, people__user=user).order_by()
        return self.filter(Q(user=user) | Q(family__in=list(families.values_list("pk", flat=True))))


class Place(Model):
    """Somewhere things are kept: a house, a room, a shelf, a box. Any of them can be inside another, and all
    that is inside one belongs to the same person or family. Ask places.Places what someone may see."""

    LONGEST, LONGEST_NOTE = 60, 300
    LETTERS, CODE = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ", 8  # nothing that looks like something else

    name = models.CharField(max_length=LONGEST)
    note = models.CharField("address or note", max_length=LONGEST_NOTE, blank=True)
    parent = models.ForeignKey("self", models.CASCADE, null=True, blank=True, related_name="places")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, null=True, related_name="places")
    family = models.ForeignKey(Group, models.CASCADE, null=True, related_name="places")
    code = models.CharField(max_length=CODE, unique=True, default=new_code, editable=False)

    objects = PlaceQuerySet.as_manager()

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(user__isnull=False, family__isnull=True) | Q(user__isnull=True, family__isnull=False),
                name="place_has_one_holder",
            ),
        ]

    def __str__(self):
        return self.name

    @staticmethod
    def held_by(holder) -> dict:
        """The columns that make it this person's or this family's."""
        family = isinstance(holder, Group)
        return {"user": None if family else holder, "family": holder if family else None}

    @property
    def whose(self) -> dict:
        return {"user": self.user, "family": self.family}


HERE = {"binned_at": None, "gone": ""}  # what the columns of a thing say that someone has now


class HereManager(models.Manager):
    """The things people have now. What a collection's `items` gives goes through this too."""

    def get_queryset(self):
        return super().get_queryset().filter(**HERE)


JOINED = "join"  # what Item.gone says of a copy that is counted with another one now: see copies.join()


class EveryManager(models.Manager):
    """Also what was let go or is in the bin. A copy that is counted with another one isn't a thing any more, and only
    waits in case that is undone."""

    def get_queryset(self):
        return super().get_queryset().exclude(gone=JOINED)


class JoinedManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(gone=JOINED)


ADDS = ("owner", "manager", "member")
CHANGES_ALL = ("owner", "manager")


class Item(Model):
    """One thing: one edition of a book, one pressing of an album. Copies that differ in condition, price or
    signature are items of their own: see copies.py."""

    class Condition(models.TextChoices):
        NEW = "new", _("New")
        FINE = "fine", _("Like new")
        GOOD = "good", _("Good")
        WORN = "worn", _("Worn")
        DAMAGED = "damaged", _("Damaged")

    # What always goes with the box that a thing is in.
    FOLLOWS = ("collection_id", "owner_id", "place_id", "copies", "added_by_id")

    class Gone(models.TextChoices):
        SOLD = "sold", _("Sold")
        GIVEN = "given", _("Given away")
        LOST = "lost", _("Lost")

    collection = models.ForeignKey(Collection, models.CASCADE, related_name="items")
    # The box set it came in, which is never in another one. See boxes.py.
    box = models.ForeignKey("self", models.CASCADE, null=True, blank=True, related_name="contents")

    # What it is. details.py reads and writes these, and knows whose word each one is.
    title = models.CharField(max_length=300)
    maker = models.CharField(max_length=300, blank=True)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    identifier = models.CharField("barcode or number", max_length=60, blank=True, db_index=True)
    amazon = models.CharField("page at Amazon", max_length=40, blank=True)  # its number or page there: see amazon.py
    series = models.CharField(max_length=200, blank=True)
    series_number = models.CharField("number in series", max_length=20, blank=True)
    data = models.JSONField(default=dict, blank=True)  # the collection's fields, by key
    cover = models.CharField(max_length=40, blank=True)  # the name of the Picture shown for it
    cover_color = models.CharField(max_length=7, blank=True)
    # The picture of its spine on the shelf. Only spines.py writes these. Without one, a spine is drawn.
    spine = models.CharField(max_length=40, blank=True)
    spine_ratio = models.FloatField(default=0)  # its width over its height
    spine_own = models.BooleanField(default=False)  # someone chose it, or chose to have none
    spine_asked_at = models.DateTimeField(null=True, blank=True)  # when the source was last asked for one

    # Where that came from.
    source = models.CharField(max_length=30, blank=True)
    source_id = models.CharField(max_length=80, blank=True)
    source_url = models.URLField(max_length=500, blank=True)
    synced = models.JSONField(default=dict, blank=True)  # what the source last said, by path
    edited = models.JSONField(default=list, blank=True)  # the paths where someone's own value stands
    checked_at = models.DateTimeField(null=True, blank=True)  # when the source was last asked
    retry_at = models.DateTimeField(null=True, blank=True)  # not before this, after it failed

    # Your copy. Read belongs_to for whose it is: what an empty owner means depends on the collection.
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, related_name="owned_items"
    )
    condition = models.CharField(max_length=8, choices=Condition, blank=True)
    # Not everyone who sees the thing may know this. Pages show `where`, which places.Places fills in.
    place = models.ForeignKey(Place, models.SET_NULL, null=True, blank=True, related_name="items")
    copies = models.PositiveSmallIntegerField(default=1)
    signed = models.BooleanField(default=False)
    signed_by = models.CharField(max_length=200, blank=True)
    acquired_on = models.DateField("got it on", null=True, blank=True)
    store = models.CharField("bought from", max_length=120, blank=True)
    price = models.DecimalField("paid", max_digits=10, decimal_places=2, null=True, blank=True)  # for all copies
    # What someone says it is worth now, for all copies too. What a service says is a MarketPrice. Read worth.
    value = models.DecimalField("worth now", max_digits=10, decimal_places=2, null=True, blank=True)
    valued_on = models.DateField("valued on", null=True, blank=True)
    notes = models.TextField(blank=True)

    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, related_name="+")
    added_at = models.DateTimeField(auto_now_add=True)
    changed_at = models.DateTimeField(auto_now=True)

    # Once it was let go. These and the bin are only written by removing.py.
    gone = models.CharField(max_length=5, choices=Gone, blank=True)  # empty while someone has it
    gone_on = models.DateField("when it went", null=True, blank=True)
    gone_to = models.CharField("who has it now", max_length=120, blank=True)
    gone_for = models.DecimalField("got for it", max_digits=10, decimal_places=2, null=True, blank=True)
    binned_at = models.DateTimeField(null=True, blank=True, db_index=True)  # empty unless it is in the bin
    binned_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, related_name="+")

    objects = HereManager()
    # Also what was let go or is in the bin. For what has to reach every row, such as deleting an account.
    everything = EveryManager()
    joined = JoinedManager()

    # Set by someone who knows better than work_key's guess, for a thing that is or isn't the same work as another.
    same_as = models.CharField(max_length=200, blank=True, editable=False)

    # Kept by save(), so sorting and searching work the same on every database.
    sort_title = models.CharField(max_length=300, editable=False)
    series_key = models.CharField(max_length=200, editable=False, blank=True)  # the same for every way of writing it
    series_place = models.FloatField(null=True, editable=False)
    # The same for every edition and format of one work. Compared within a type only. Empty when it can't be told.
    work_key = models.CharField(max_length=200, editable=False, blank=True)
    # The same for every copy of one printing of a card, in any finish. Empty for what isn't a card: see copies.py.
    card_key = models.CharField(max_length=200, editable=False, blank=True, default="")
    search_text = models.TextField(editable=False)  # only what everyone who sees it may find it by, so not its place
    private_text = models.TextField(editable=False, default="")  # what only some may find it by: see private.py

    # Its place, for the person looking. Stays empty until places.Places.tell() says they may know.
    where = None
    # That it is lent out, as far as the person looking may know: see lending.loans.tell().
    lent = None
    # Set by lists.showing on a thing that the person looking only sees in a list: its page and cover are in there.
    door = None
    # Set by private.withhold() on one that lacks what the person looking may not know.
    withheld = False
    # How many things are in it. Set by boxes.tell().
    inside = 0
    # How many things belong with it. Set by additions.tell().
    along = 0
    # What a source just said it is an expansion of, until save() has kept that. See details.take().
    extends = None
    # How many copies its tile stands for, where it stands for others too. Set by copies.tell_piled().
    piled = 0
    # What the market pays, for the person looking. Stays empty until values.tell() says they may know.
    market = None
    # Whose it is, for the person looking. Stays empty where that is obvious: see copies.tell_whose().
    whose = ""

    class Meta:
        ordering = ["sort_title", "pk"]
        indexes = [
            models.Index(fields=["collection", "sort_title"]),
            models.Index(fields=["collection", "-added_at"]),
            models.Index(fields=["collection", "series_key", "series_place"]),
            models.Index(fields=["source", "checked_at"]),
            models.Index(fields=["collection", "work_key"]),
            models.Index(fields=["collection", "card_key"]),
        ]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        from . import copies, details

        if self.withheld:
            raise ValueError("saving this would lose what was withheld from it")
        if self.box_id:
            self.follow(self.box)
        self.identifier = identifiers.tidy(self.identifier)
        self.signed = self.signed or bool(self.signed_by)
        plain_title = _without_article(self.title)
        held = seasons.read(self.data)
        self.sort_title = f"{plain_title[:290]} {int(held[0]):04d}" if held else plain_title[:300]
        self.series_key = _without_article(self.series)[:200]
        makers = details.split(self.maker)
        named = makers and copies.title_tells(self.collection.type, self.title)
        guess = f"{_plain(plain_title)[:120]}|{_plain(makers[0])[:70]}" if named else ""
        self.work_key = self.same_as or guess
        self.card_key = copies.card_key(self)
        place = re.search(r"\d+(\.\d+)?", self.series_number)
        self.series_place = float(place[0]) if place else None
        self.file()
        new = self._state.adding
        super().save(*args, **kwargs)
        if not new and not self.box_id:
            for thing in self.contents.all():
                if thing.follow(self):
                    thing.save()
        if (new or self.extends is not None) and self.collection.type.additions:
            from . import additions

            told, self.extends = self.extends, None
            additions.settle(self, told or (), new=new)

    def follow(self, box) -> bool:
        """Takes over from its box what always goes with it, and says whether that changed anything."""
        behind = [name for name in self.FOLLOWS if getattr(self, name) != getattr(box, name)]
        for name in behind:
            setattr(self, name, getattr(box, name))
        return bool(behind)

    def file(self) -> None:
        """Works out what search finds it by. Values of fields that its collection doesn't have aren't shown, so
        it isn't found by those."""
        told, private = [], [self.store, self.notes]
        for field in self.collection.fields:
            (private if field.get("private") else told).append(self.data.get(field["key"]))
        told += [
            self.called, self.maker, self.year, self.identifier, self.series, self.signed_by,
        ]  # fmt: skip
        self.search_text, self.private_text = (
            "\n".join(" ".join(p) if isinstance(p, list) else str(p) for p in parts if p not in (None, "")).lower()
            for parts in (told, private)
        )

    @property
    def called(self) -> str:
        """Its title, with the seasons that are in it."""
        return ", ".join(filter(None, (self.title, seasons.named(seasons.read(self.data)))))

    def _words(self, *, spine: bool) -> str:
        """What its spine or cover is called: also what tells it from others with the same title, which the eye gets
        from the picture. A screen reader has only this. Everyone who sees the thing gets it, so nothing private.

        It starts with the words that are shown and in their order, for people who tell their computer what to press."""
        machine = self.look.machine.says if self.look.machine else ""
        shown = (self.called, machine, self.maker) if spine else (self.called, self.maker, machine)
        printing = f"{self.series} {self.series_number}".strip() if self.collection.type.series_label == "Set" else ""
        told = ("" if machine else self.kind_value, printing, self.open_value("edition"), self.open_value("variety"))
        parts = dict.fromkeys(str(part) for part in (*shown, *told, self.dated) if part)
        return ". ".join(filter(None, (", ".join(parts), self.lent.says if self.lent else "")))

    @property
    def spine_words(self) -> str:
        return self._words(spine=True)

    @property
    def cover_words(self) -> str:
        return self._words(spine=False)

    @property
    def belongs_to(self):
        """Whose it is, or None when it belongs to everyone who shares the collection."""
        return self.owner or (None if self.collection.joint else self.collection.owner)

    @property
    def times(self) -> int:
        """How many copies there are where it is shown: of itself, or of all that its tile stands for."""
        return self.piled or self.copies

    @property
    def worth(self):
        """What all copies are worth now: what someone said, or else the market price. None when nobody knows."""
        if self.value is not None:
            return self.value
        return self.market.amount * self.copies if self.market else None

    @property
    def worth_on(self):
        """The day that is from. None when nobody said."""
        if self.value is not None:
            return self.valued_on
        return timezone.localdate(self.market.found_at) if self.market else None

    def can_change(self, user) -> bool:
        whose, role = self.belongs_to, self.collection.role_of(user)
        if role in CHANGES_ALL or (role and whose == user):
            return True
        return role in ADDS and whose is None and self.added_by_id == user.pk

    def can_move(self, user) -> bool:
        """Moving can take a thing out of others' sight, so only its owner may, or who looks after them."""
        return acts_for(user, self.belongs_to) if self.belongs_to else self.can_change(user)

    @property
    def href(self) -> str:
        if self.door:
            return self.door.href_of(self)
        if self.collection.public:
            return reverse("public_item", args=[self.collection.public_token, self.pk])
        return reverse("item", args=[self.pk])

    def _cover_href(self, name: str) -> str:
        if self.door:
            return self.door.cover_href_of(self, name)
        if self.collection.public:
            return reverse("public_cover", args=[self.collection.public_token, self.pk, name])
        return reverse("item_cover", args=[self.pk, name])

    @property
    def cover_href(self) -> str:
        return self._cover_href(self.cover)

    @property
    def small_cover_href(self) -> str:
        return self._cover_href(self.small_cover)

    @property
    def spine_href(self) -> str:
        return self._cover_href(self.spine)

    @property
    def page_cover_href(self) -> str:
        return self._cover_href(self.page_cover)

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
    def page_cover(self) -> str:
        """The size for its own page. The largest is a link away."""
        return self.cover.replace(".jpg", "-m.jpg")

    def open_value(self, key: str):
        """One of the type's fields, for what is shown to everyone who sees the thing. Empty when it is private."""
        hidden = any(field["key"] == key and field.get("private") for field in self.collection.type.fields)
        return None if hidden else self.data.get(key)

    @property
    def dated(self) -> str:
        """Its year, with the mint of a coin as collectors write it: 1909-S."""
        return "-".join(str(part) for part in (self.year, self.open_value("mint_mark")) if part)

    @property
    def kind_value(self) -> str:
        """Its value for the field its collection is filtered by."""
        field = self.collection.type.filter_field
        return wording.said(self.data.get(field["key"], ""), self.collection.type) if field else ""

    @property
    def which(self) -> str:
        """What sets it apart from other editions in the same format."""
        printing = f"{self.series} {self.series_number}".strip() if self.collection.type.series_label == "Set" else ""
        held = seasons.named(seasons.read(self.data))
        parts = (
            printing, held, self.open_value("edition"), self.open_value("variety"), self.open_value("file"), self.dated,
        )  # fmt: skip
        return ", ".join(str(part) for part in parts if part)

    @property
    def told_apart(self) -> str:
        """What sets a copy of a card apart from another one of the same printing, for who sees the thing."""
        finish = wording.said(self.open_value("finish") or "", self.collection.type)
        said = [finish, self.open_value("edition"), self.open_value("language")]
        if grade := self.open_value("grade"):
            said.append(" ".join(filter(None, (self.open_value("graded_by"), str(grade)))))
        said.append(self.get_condition_display())
        if self.signed:
            said.append(_("Signed"))
        return ", ".join(str(one) for one in said if one)

    @property
    def details(self) -> list[dict]:
        """The collection's fields that have a value, ready to show."""
        shown = []
        for field in self.collection.fields:
            value = self.data.get(field["key"])
            if value not in (None, "", []):
                if field.get("spans"):
                    value = seasons.shown(seasons.read(self.data))
                value = ", ".join(value) if isinstance(value, list) else value
                value = wording.said(value, self.collection.type) if field["kind"] == "choice" else value
                value = clock.day(value) if field["kind"] == "date" else value
                shown.append({**field, "value": value, "lines": str(value).splitlines()})
        return shown


class Addition(Model):
    """That a thing belongs with another one: an expansion with its game. It can belong with several.

    The other one doesn't have to be here. Its name and number at a source stay, so that the two find each other
    when it comes. additions.py writes these and says which count."""

    item = models.ForeignKey(Item, models.CASCADE, related_name="belongs_with")
    base = models.ForeignKey(Item, models.SET_NULL, null=True, related_name="additions")
    title = models.CharField(max_length=300)  # of the base
    key = models.CharField(max_length=200, editable=False, db_index=True)  # the same for every way of writing it
    source = models.CharField(max_length=30, blank=True)
    source_id = models.CharField(max_length=80, blank=True)  # without the platform that Item.source_id can end with
    apart = models.BooleanField(default=False)  # someone said that it doesn't belong there

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["item", "base"], name="one_addition_each")]
        indexes = [models.Index(fields=["source", "source_id"])]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        from hoardstuff.lookup.series import plain_title

        self.title = self.title[:300]
        self.key = plain_title(self.title)[:200]
        super().save(*args, **kwargs)


class AdditionList(Model):
    """What a source lists as made to go with a thing. additions.py lays what someone has beside it."""

    item = models.OneToOneField(Item, models.CASCADE, related_name="addition_list")
    source = models.CharField(max_length=30, blank=True)  # empty when none lists any
    source_url = models.URLField(max_length=500, blank=True)
    members = models.JSONField(default=list)  # lookup.Member, without what is empty
    left_out = models.JSONField(default=list)  # the keys of members that nobody here is after
    off = models.BooleanField(default=False)  # someone doesn't want to know what is missing
    checked_at = models.DateTimeField(null=True)
    retry_at = models.DateTimeField(null=True)  # not before this, after it failed

    def __str__(self):
        return self.item.title

    def whole(self):
        from hoardstuff import lookup

        members = [lookup.Member(**member) for member in self.members]
        return lookup.WholeSeries(self.item.title, members, source_url=self.source_url, source=self.source)


class Tag(Model):
    """A code that someone put on one thing or one place: a sticker with a number, a label from here, an NFC tag.

    It isn't unique: two homes can both have bought stickers that start at 1. tags.py says whose counts."""

    LONGEST = 500  # a QR code can hold a whole address

    item = models.ForeignKey(Item, models.CASCADE, null=True, related_name="tags")
    place = models.ForeignKey(Place, models.CASCADE, null=True, related_name="tags")
    code = models.CharField(max_length=LONGEST)
    key = models.CharField(max_length=LONGEST, db_index=True, editable=False)  # what it is looked for by
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return self.code

    def save(self, *args, **kwargs):
        from . import tags

        self.key = tags.key_of(self.code)
        super().save(*args, **kwargs)


class Series(Model):
    """What a source lists in a series that things in this collection are in, or what one maker made. series.py lays
    the two side by side."""

    collection = models.ForeignKey(Collection, models.CASCADE, related_name="series")
    series_key = models.CharField(max_length=200)  # as on Item
    by = models.CharField(max_length=10, blank=True, default="")  # "maker" when the key is a maker's, and not a series'
    name = models.CharField(max_length=200)
    source = models.CharField(max_length=30, blank=True)  # empty when none lists it, or none was asked
    source_url = models.URLField(max_length=500, blank=True)
    members = models.JSONField(default=list)  # lookup.Member, without what is empty
    left_out = models.JSONField(default=list)  # the keys of members that nobody here is after
    off = models.BooleanField(default=False)  # someone doesn't want to know what is missing
    checked_at = models.DateTimeField(null=True)
    retry_at = models.DateTimeField(null=True)  # not before this, after it failed

    class Meta:
        constraints = [models.UniqueConstraint(fields=["collection", "by", "series_key"], name="one_list_each")]

    def __str__(self):
        return self.name

    def whole(self):
        from hoardstuff import lookup

        members, kind = [lookup.Member(**member) for member in self.members], self.collection.type.lookup
        return lookup.WholeSeries(
            self.name, members, source_url=self.source_url, source=self.source, kind=kind, by=self.by
        )


class KeptPictures(models.Manager):
    """The pictures that nobody took away. What an item's `pictures` gives goes through this too."""

    def get_queryset(self):
        return super().get_queryset().filter(dropped_at=None)


class Picture(Model):
    """A picture of one item: the one its source has, or one someone added. Item.cover names the one shown."""

    class Cut(models.TextChoices):
        """What was cut out of a photo of art. The keywords come from the image alone where there is one."""

        IMAGE = "image", _("Only the image")
        AROUND = "around", _("With what is around it")

    item = models.ForeignKey(Item, models.CASCADE, related_name="pictures")
    name = models.CharField(max_length=40, unique=True)
    source_url = models.URLField(max_length=500, blank=True)  # empty for one that someone added
    caption = models.CharField(max_length=120, blank=True)
    color = models.CharField(max_length=7)  # for the spine
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, related_name="+")
    added_at = models.DateTimeField(auto_now_add=True)
    dropped_at = models.DateTimeField(null=True, db_index=True)  # taken away, but it can still come back
    cut = models.CharField(max_length=6, choices=Cut, blank=True, default="")

    objects = KeptPictures()
    everything = models.Manager()

    class Meta:
        ordering = ["pk"]

    @property
    def small(self) -> str:
        return self.name.replace(".jpg", "-s.jpg")

    @property
    def medium(self) -> str:
        return self.name.replace(".jpg", "-m.jpg")


class OldPicture(Model):
    """A file that nothing shows any more: a spine that a thing had, or the picture of a wish. It stays as long as a
    picture that was taken away, so that it can come back. Written by old_pictures.py."""

    name = models.CharField(max_length=40, unique=True)
    item = models.ForeignKey(Item, models.CASCADE, null=True, related_name="+")
    person = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, null=True, related_name="+")  # whose wish
    dropped_at = models.DateTimeField(default=timezone.now, db_index=True)


class Action(Model):
    """One thing that someone did, to one item or to many, so that all of it can be undone. See history.py."""

    class Kind(models.TextChoices):
        ADD = "add", _("Added")
        EDIT = "edit", _("Changed")
        MOVE = "move", _("Moved to another collection")
        PLACE = "place", _("Put somewhere else")
        REMOVE = "remove", _("Removed")
        BACK = "back", _("Put back")
        IMPORT = "import", _("Imported")
        BOX = "box", _("Put in a box or taken out")
        APART = "apart", _("Set apart from other copies")
        JOIN = "join", _("Counted together with another copy")
        PICTURE = "picture", _("Changed the pictures")
        FILES = "files", _("Changed the files")
        TAGS = "tags", _("Changed the codes")
        LOAN = "loan", _("Changed a loan")
        WISHES = "wishes", _("Changed a wish list")
        PLACES = "places", _("Changed a place")
        SOURCE = "source", _("Updated from its source")
        LISTS = "lists", _("Changed what is in a list")
        YOURS = "yours", _("Changed what you noted for yourself")
        UNDO = "undo", _("Undid a change")
        REDO = "redo", _("Did a change again")

    by = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="actions")
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    kind = models.CharField(max_length=10, choices=Kind)
    also = models.JSONField(null=True)  # what it did that only this person may know of: see history.Beside
    final = models.BooleanField(default=False)  # it can't be undone
    undone_at = models.DateTimeField(null=True)
    undoes = models.ForeignKey("self", models.SET_NULL, null=True, related_name="+")

    class Meta:
        ordering = ["-pk"]

    @property
    def can_undo(self) -> bool:
        return not self.final and self.undone_at is None


class ItemChange(Model):
    """What changed about an item, and who or which source changed it."""

    item = models.ForeignKey(Item, models.CASCADE, related_name="changes")
    at = models.DateTimeField(auto_now_add=True, db_index=True)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, related_name="+")
    source = models.CharField(max_length=30, blank=True)  # empty when a person did it
    values = models.JSONField()  # {path: [old, new]}
    action = models.ForeignKey(Action, models.SET_NULL, null=True, related_name="changes")  # what it was part of

    class Meta:
        ordering = ["-pk"]


class MarketPrice(Model):
    """What a service said one copy of a thing sells for. values.py asks, and says who may know."""

    item = models.OneToOneField(Item, models.CASCADE, related_name="market_price")
    amount = models.DecimalField(max_digits=10, decimal_places=2, null=True)  # empty when nobody had a price
    currency = models.CharField(max_length=3)  # the server's at the time, which amount is in
    source = models.CharField(max_length=30, blank=True)  # the key of a plugin
    about = models.CharField(max_length=200, blank=True)  # which price it is, such as "Complete in its box"
    url = models.URLField(max_length=500, blank=True)
    # Whose key it was asked with, when the service lets only that person see the answer.
    holder = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, null=True, related_name="+")
    found_at = models.DateTimeField(null=True)  # when it said so, which stays when it has nothing newer to say
    found_for = models.CharField(max_length=64, blank=True)  # a digest of what the thing was like then
    asked_at = models.DateTimeField()  # the last time a service answered, also without a price
    retry_at = models.DateTimeField(null=True)  # not before this, after a service failed

    class Meta:
        indexes = [models.Index(fields=["asked_at"])]
