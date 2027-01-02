"""What a plugin gets to see and do: one person, looking at one collection. See features.py. For one who looks at all
of them, see around.py.

What it is given are stand-ins, with only what a plugin may know of a thing. The real ones are behind a name with an
underscore, which packages/code.py refuses."""

from collections import Counter, defaultdict
from collections.abc import Callable, Hashable
from functools import cached_property
from typing import NamedTuple
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.http import Http404
from django.urls import reverse

from hoardstuff import asked, extras, packages
from hoardstuff.bundles import keeping
from hoardstuff.bundles.models import Bundle as Kept
from hoardstuff.bundles.models import Inside
from hoardstuff.inventory import copies, details, looks
from hoardstuff.inventory.access import open_to_change, shelve, shelves_of
from hoardstuff.inventory.forms import PlaceField
from hoardstuff.inventory.models import ADDS, CHANGES_ALL, Collection, Item
from hoardstuff.inventory.places import Places
from hoardstuff.inventory.searching import matching
from hoardstuff.kept import until_changed
from hoardstuff.lending import loans
from hoardstuff.packages.plugin_checking import READS
from hoardstuff.together import held

from .asking import need


def _private_in(shelf) -> set[str]:
    """The details that a plugin never gets."""
    fields = [field for field in details.fields_of(shelf) if field.private]
    return {field.path.removeprefix("data.") for field in fields if field.path.startswith("data.")}


class Told(NamedTuple):
    """What a thing says it is, for Here.alike()."""

    title: str
    maker: str
    year: int | None
    series: str
    data: dict  # without the private details


NOTHING = {"title": "", "maker": "", "year": None, "series": "", "details": {}}  # for what a job doesn't read


class Found(NamedTuple):
    """Something in one of the collections that a person can see."""

    n: int  # its number
    here: bool  # in this collection
    mine: bool  # theirs, or everyone's


@until_changed(most=400)  # each collection, by what each plugin makes of its things
def _alike(
    shelf: int, how: Callable[[Told], Hashable], reads: tuple[str, ...] = READS
) -> dict[Hashable, list[tuple[int, int | None]]]:
    """The things of a collection by what *how* makes of them, each with whose it is. The same for whoever looks, so
    nothing of a person can be in it. *how* is only told what is in *reads*."""
    shelf = Collection.objects.get(pk=shelf)
    usual, hidden = None if shelf.joint else shelf.owner_id, _private_in(shelf)
    found = defaultdict(list)
    rows = Item.objects.filter(collection=shelf).order_by("sort_title", "pk")
    for n, owner, data, *said in rows.values_list("pk", "owner_id", "data", "title", "maker", "year", "series"):
        data = {key: value for key, value in data.items() if key not in hidden}
        told = Told(*said, data)
        if left_out := {name: blank for name, blank in NOTHING.items() if name not in reads}:
            told = told._replace(**{"data" if name == "details" else name: blank for name, blank in left_out.items()})
        found[how(told)].append((n, owner or usual))
    return dict(found)


class Thing:
    """Something in a collection."""

    def __init__(self, item, here: Here):
        self._item, self._here = item, here

    _of_type = property(lambda self: self._item.collection.type)  # for said("Foil", thing)

    def __eq__(self, other):
        return isinstance(other, Thing) and self.n == other.n

    def __hash__(self):
        return self.n

    def __str__(self):
        return self.called

    n = property(lambda self: self._item.pk)
    title = property(lambda self: self._item.title)
    called = property(lambda self: self._item.called)  # also which season it is
    maker = property(lambda self: self._item.maker)
    year = property(lambda self: self._item.year)
    series = property(lambda self: self._item.series)
    series_number = property(lambda self: self._item.series_number)
    dated = property(lambda self: self._item.dated)  # its year, with the mint of a coin: 1909-S
    copies = property(lambda self: self._item.copies)
    href = property(lambda self: self._item.href)
    has_picture = property(lambda self: bool(self._item.cover))
    small_picture = property(lambda self: self._item.small_cover_href)  # its address, when it has one
    kind = property(lambda self: self._item.collection.type.lookup)  # as in a collection.json: "books"
    within = property(lambda self: self._item.collection.name)  # the name of its collection

    @property
    def data(self) -> dict:
        """The details of its type, without the private ones."""
        hidden = self._here._private_fields(self._item.collection)
        return {key: value for key, value in self._item.data.items() if key not in hidden}

    @property
    def can_change(self) -> bool:
        return self._item.can_change(self._here._user)

    @property
    def free(self) -> int:
        """How many copies are in nothing that holds things. After Here.rows_of()."""
        return self._item.free

    @property
    def rows(self) -> list[Row]:
        """Where the others are. After Here.rows_of()."""
        return [Row(row, self._here) for row in self._item.bundled]

    @property
    def whose(self) -> str:
        """Who it belongs to, or nothing when that is everyone."""
        need(self._here._asks, "people")
        return str(self._item.belongs_to or "")

    @property
    def lent(self) -> str:
        """That it is lent out, as far as the person may know."""
        need(self._here._asks, "loans")
        if not hasattr(self._item, "lent"):
            loans.tell(self._here._user, self._item)
        return str(self._item.lent.says) if self._item.lent else ""


class Place:
    """Where something is kept, for {% place %} on a page. Whose place it is, and what else is there, stays here."""

    def __init__(self, place):
        self._place = place

    def __str__(self):
        return self._place.path


class Row:
    """Some copies of one thing, in one part of a bundle."""

    def __init__(self, row: Inside, here: Here):
        self._row, self._here = row, here

    n = property(lambda self: self._row.pk)
    part = property(lambda self: self._row.part)
    count = property(lambda self: self._row.count)

    @cached_property
    def thing(self) -> Thing:
        return Thing(self._row.item, self._here)

    @cached_property
    def bundle(self) -> Bundle:
        return Bundle(self._row.bundle, self._here)


class Bundle:
    """One thing that the plugin keeps, such as a deck."""

    def __init__(self, kept: Kept, here: Here):
        self._kept, self._here = kept, here

    def __eq__(self, other):
        return isinstance(other, Bundle) and self.n == other.n

    def __hash__(self):
        return self.n

    def __str__(self):
        return str(self._kept)

    n = property(lambda self: self._kept.pk)
    kind = property(lambda self: self._kept.kind)
    name = property(lambda self: self._kept.name)
    href = property(lambda self: self._kept.href)
    data = property(lambda self: dict(self._kept.data))

    @property
    def can_change(self) -> bool:
        shelf = self._here._shelf_of(self._kept)
        return shelf.role in ADDS and keeping.can_change(self._kept, self._here._user)

    @property
    def owner(self) -> str:
        need(self._here._asks, "people")
        return str(self._kept.owner or "")

    @property
    def place(self) -> Place | None:
        """Where it is, for {% place %} on a page, or None when the person may not know."""
        need(self._here._asks, "places")
        self._here._places.tell(self._kept)
        return Place(self._kept.where) if self._kept.where else None


class Shelf:
    """A collection."""

    def __init__(self, shelf, asks: dict, plugin: str):
        self._shelf, self._asks, self._plugin = shelf, asks, plugin

    _of_type = property(lambda self: self._shelf.type)

    n = property(lambda self: self._shelf.pk)
    name = property(lambda self: self._shelf.name)
    kind = property(lambda self: self._shelf.type.lookup)  # as in a collection.json: "books"
    href = property(lambda self: reverse("collection", args=[self.n]))
    several = property(lambda self: len(self._shelf.people) > 1)  # whether more than one person has things in it
    can_add = property(lambda self: self._shelf.role in ADDS)
    can_manage = property(lambda self: self._shelf.role in CHANGES_ALL)
    says = property(lambda self: self._shelf.type.plugins.get(self._plugin, {}))  # what its type tells the plugin

    def about(self, maker: str) -> dict:
        """What a package tells the plugin about the things of a maker, such as a card game. Nothing for one that no
        package is about."""
        return packages.told(self._plugin, maker)

    def known(self) -> list[str]:
        """The makers that a package tells the plugin something about."""
        return packages.told_of(self._plugin)

    def makers(self) -> list[str]:
        """Those of the things in it, the one with the most first."""
        here = self._shelf.items.exclude(maker="").order_by().values_list("maker").annotate(n=Count("pk"))
        return [maker for maker, _n in Counter(dict(here)).most_common()]


def _filled(known: dict) -> str:
    return urlencode({name: value for name, value in known.items() if value})


class Someone:
    """One person who looks at something. What the stand-ins ask of a Here or an Around."""

    def __init__(self, request, installed):
        self._request, self._installed = request, installed
        self._user, self._asks = request.user, installed.spec.get("permissions", {})
        self._private: dict[int, set[str]] = {}

    _of_type = None  # the type it is about, for said(…, here), when it is only about one

    @cached_property
    def _places(self) -> Places:
        return Places(self._user)

    def _private_fields(self, shelf) -> set[str]:
        if shelf.pk not in self._private:
            self._private[shelf.pk] = _private_in(shelf)
        return self._private[shelf.pk]

    def _shelf_of(self, kept) -> Collection:
        """The collection of a bundle, with the role that this person has there."""
        raise NotImplementedError

    def _known(self, numbers, shelves: dict[int, Collection]) -> dict[int, Thing]:
        need(self._asks, "things")
        items = Item.objects.filter(collection__in=list(shelves)).select_related("owner")
        items = items.defer("search_text", "private_text", "notes", "synced", "edited").in_bulk(set(numbers))
        return {item.pk: Thing(item, self) for item in shelve(items.values(), shelves)}


class Here(Someone):
    """One person, looking at one collection."""

    _of_type = property(lambda self: self._shelf.type)

    def __init__(self, request, shelf, installed):
        super().__init__(request, installed)
        self._shelf = shelf
        self.shelf = Shelf(shelf, self._asks, installed.key)
        self.asked, self.posted = request.GET, request.POST  # what the address and the form say
        self.is_form = request.method == "POST"

    def _shelf_of(self, kept) -> Collection:
        return self._shelf

    @cached_property
    def _shelves(self) -> dict[int, Collection]:
        """All the collections of this type that the person can see."""
        return shelves_of(self._user, type=self._shelf.type_id) | {self._shelf.pk: self._shelf}

    def _changes(self) -> None:
        if not self.is_form:
            raise RuntimeError("a page that is only opened changes nothing: use @page(…, post=True) or here.is_form")

    # ---- what the address and the form say

    def number(self, name: str) -> int:
        """The number of a row, a bundle or a thing in the form or the address, or 0."""
        return asked.number(self.posted.get(name) or self.asked.get(name))

    def numbers(self, name: str) -> list[int]:
        return asked.numbers(self.posted.getlist(name))

    def how_many(self, name: str) -> int:
        """How many copies the form says, at least one."""
        return asked.how_many(self.posted.get(name), copies.MOST)

    def not_there(self):
        """For what doesn't exist, or isn't theirs to know of: raise here.not_there()."""
        return Http404()

    def only_managers(self) -> None:
        """Nobody else gets past this."""
        if not self.shelf.can_manage:
            raise PermissionDenied

    # ---- what the plugin keeps

    def _kind_of(self, name: str):
        return self._installed.kinds[name]

    def bundles(self, kind: str, *, can_change: bool = False) -> list[Bundle]:
        """Those of this collection, by name. With *can_change*, only the ones that this person can put things in."""
        kind = self._kind_of(kind)
        if can_change:
            return [Bundle(kept, self) for kept in keeping.open_to(kind, self._shelf, self._user)]
        found = list(keeping.of_kind(kind, self._shelf).select_related("owner", "place"))
        for kept in found:
            kept.collection = self._shelf
        return [Bundle(kept, self) for kept in found]

    def bundle(self, kind: str, n: int, *, change: bool = False) -> Bundle:
        """One of them. Nobody gets past this who may not see it, or with *change* not change it. In a form it is then
        this person's alone to change until the page is done, so that nothing that others kept in it gets lost."""
        if change and self.is_form:
            list(held(Kept.objects.filter(pk=n)))
        kept = keeping.of_kind(self._kind_of(kind), self._shelf).select_related("owner", "place").filter(pk=n).first()
        if not kept:
            raise Http404
        kept.collection = self._shelf
        found = Bundle(kept, self)
        if change and not found.can_change:
            raise PermissionDenied
        return found

    def is_full(self, kind: str) -> bool:
        """Whether the collection has as many as there can be."""
        return keeping.of_kind(self._kind_of(kind), self._shelf).count() >= self._kind_of(kind).most

    def alone(self) -> None:
        """From here to the end of the page, nobody else who calls this for the same collection gets on. For a form
        that first looks at what there is: so two clicks don't start two."""
        self._changes()
        Collection.objects.select_for_update().get(pk=self._shelf.pk)

    def start(self, kind: str, name: str, data: dict, **more) -> Bundle:
        """Keeps something new. *more* can have a `place`, from place_field()."""
        self._changes()
        kind = self._kind_of(kind)
        if not (self.shelf.can_add if kind.owned else self.shelf.can_manage):
            raise PermissionDenied
        place = more.get("place")
        kept = keeping.start(kind, self._shelf, name, data, owner=self._user, place=place and place._place)
        return Bundle(kept, self)

    def change(self, bundle: Bundle, **values) -> None:
        """Writes the `name`, the `data` or the `place` of one. What its kind has as `open` can be written by everyone
        who can add things."""
        now, kind = bundle._kept.data, self._kind_of(bundle.kind)
        new = values["data"] if values.keys() == {"data"} else None
        if new is None or any(new.get(name) != now.get(name) for name in {*new, *now} - {*kind.open}):
            self._may(bundle)
        elif not self.shelf.can_add:
            raise PermissionDenied
        self._changes()
        values = {name: values[name] for name in ("name", "data", "place") if name in values}
        if place := values.get("place"):
            values["place"] = place._place
        keeping.change(bundle._kept, **values)

    def delete(self, bundle: Bundle) -> None:
        self._may(bundle)
        bundle._kept.delete()

    def empty(self, bundle: Bundle) -> None:
        self._may(bundle)
        bundle._kept.inside.all().delete()

    def _may(self, bundle: Bundle, *things: Thing) -> None:
        self._changes()
        if not bundle.can_change or not all(thing.can_change for thing in things):
            raise PermissionDenied

    # ---- things, and where they are

    def thing(self, n: int, *, change: bool = False) -> Thing:
        need(self._asks, "things")
        item = open_to_change(self._user, n) if change else self._shelf.items.filter(pk=n).first()
        if not item or item.collection_id != self._shelf.pk:
            raise Http404
        item.collection = self._shelf
        return Thing(item, self)

    def things(self, query: str = "", *, maker: str = "", can_change: bool = False, among=None) -> list[Thing]:
        """What is in the collection, by the words in it that a plugin may know: never those of private notes, and where
        a thing is only with `places`. *among* are the numbers of the only ones that count."""
        need(self._asks, "things")
        items = self._shelf.items.select_related("owner")
        if maker:
            items = items.filter(maker=maker)
        if among is not None:
            items = items.filter(pk__in=list(among)[:1000])
        places = self._places if "places" in self._asks else None
        items, found = matching(items, query, places, [self._shelf], private_too=False), []
        for item in items.order_by("sort_title", "series_place", "pk"):
            item.collection = self._shelf
            if not can_change or item.can_change(self._user):
                found.append(Thing(item, self))
        return found

    def alike(self, how: Callable[[Told], Hashable]) -> dict[Hashable, list[Found]]:
        """What is in all the collections of this type that the person can see, by what *how* makes of each. That is a
        function of the plugin itself, not made on the spot, that always gives the same for the same thing: what comes
        out is remembered until something changes. So thousands of things are quick to go over."""
        need(self._asks, "things")
        found = defaultdict(list)
        for pk in self._shelves:
            for key, some in _alike(pk, how).items():
                found[key] += [Found(n, pk == self._shelf.pk, whose in (None, self._user.pk)) for n, whose in some]
        return dict(found)

    def known(self, numbers) -> dict[int, Thing]:
        """The things with these numbers, from all those collections."""
        return self._known(numbers, self._shelves)

    def rows_of(self, things: list[Thing]) -> None:
        """Finds out for each of these where its copies are: `rows` and `free`."""
        need(self._asks, "things")
        keeping.tell(*(thing._item for thing in things))

    def inside(self, bundle: Bundle) -> list[Row]:
        """What is in one, by title."""
        need(self._asks, "things")
        rows = keeping.inside_of(bundle._kept)
        if "loans" in self._asks:
            loans.tell(self._user, *{row.item_id: row.item for row in rows}.values())
        return [Row(row, self) for row in rows]

    def inside_all(self, bundles: list[Bundle]) -> dict[int, list[Row]]:
        """The same for several, by the number of each, with what was put in first first."""
        need(self._asks, "things")
        found = keeping.inside_all(bundle._kept for bundle in bundles)
        return {n: [Row(row, self) for row in rows] for n, rows in found.items()}

    def row(self, bundle: Bundle, n: int, *, change: bool = False) -> Row:
        need(self._asks, "things")
        row = bundle._kept.inside.here().select_related("item__owner").filter(pk=n).first()
        if not row:
            raise Http404
        row.bundle, row.item.collection = bundle._kept, self._shelf
        found = Row(row, self)
        if change and not found.thing.can_change:
            raise PermissionDenied
        return found

    def put(self, bundle: Bundle, thing: Thing, count: int = 1, part: str = "", *, from_others=False, alike=False):
        """Puts copies of a thing in one, and says how many. Those that are in none go first. *from_others* also takes
        them out of the others, and *alike* takes copies that are just as good but kept in another place."""
        need(self._asks, "things", "change")
        self._may(bundle, thing)
        put = keeping.put_any if alike else keeping.put
        return put(bundle._kept, thing._item, count, part, from_others=from_others)

    def take_out(self, row: Row, count: int | None = None) -> int:
        need(self._asks, "things", "change")
        self._may(row.bundle, row.thing)
        return keeping.take_out(row._row, count)

    def shift(self, row: Row, part: str, count: int | None = None) -> int:
        """Moves copies to another part."""
        need(self._asks, "things", "change")
        self._may(row.bundle, row.thing)
        return keeping.shift(row._row, part, count)

    def place_field(self, bundle: Bundle | None, **words) -> PlaceField | None:
        """A field of a form for where something is, or None when this person has no places to choose from, or it is
        in one that they can't see. *words* are its `label`, `help_text` and what it says when `empty`."""
        need(self._asks, "places")
        kept = bundle._kept if bundle else None
        if not len(self._places) or kept and self._places.hides(kept):
            return None
        field = PlaceField(self._places, initial=(kept and kept.place_id) or "", **words)
        find = field.coerce
        field.coerce = lambda n: Place(place) if (place := find(n)) else None
        return field

    # ---- what the person sees

    def address(self, page: str = "") -> str:
        """That of a page of the plugin, such as "new/"."""
        return self._installed.address(self._shelf.pk, page)

    def view_address(self, key: str) -> str:
        """That of the collection, in one of the plugin's views."""
        return f"{self.shelf.href}?view={key}"

    def scan_address(self, bundle: Bundle) -> str:
        """That of the page where things are scanned and looked up, to put them in this one too."""
        return f"{reverse('item_find', args=[self._shelf.pk])}?into={bundle.n}"

    def add_address(self, **known) -> str:
        """That of the form for something new in this collection, with what is known of it: title, maker, year, and its
        details in `data`."""
        data = known.pop("data", {})
        return f"{reverse('item_new', args=[self._shelf.pk])}?{_filled(known | {f'data.{k}': data[k] for k in data})}"

    def wish_address(self, title: str, maker: str = "", year: int | None = None) -> str:
        """That of the page where someone puts something on a wish list of their own, or nothing where the server has
        none."""
        if not extras.is_on("wish-lists"):
            return ""
        known = {"title": title, "maker": maker, "year": year, "type": self._shelf.type.slug}
        return f"{reverse('wish_start')}?{_filled(known)}"

    def say(self, text: str) -> None:
        """A message on the next page that shows."""
        messages.success(self._request, text)

    def complain(self, text: str) -> None:
        """The same for what didn't work."""
        messages.error(self._request, text)

    @property
    def wall(self) -> str:
        """The colours of the collection's wall, for a style attribute."""
        return looks.wall_style(self._shelf.wall)
