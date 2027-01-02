"""What a collection of many things is divided into, such as cards by their game: the level between the collection
and its things.

A type says what it goes by, and a collection's owner can choose something else, or nothing. It is written as "maker",
"series", or "data." and the key of a field that holds text or a choice. Everyone who opens the collection sees the
sections, so a private field never is one."""

from collections import Counter
from dataclasses import dataclass
from urllib.parse import urlencode

from django.db.models import Q
from django.utils.translation import gettext as _

from hoardstuff import kept

from . import additions
from .facets import plain
from .models import Item
from .wording import said

NOTHING = "-"  # chosen for a collection whose type has sections
EVERYTHING, UNSAID = "_all", "_none"  # in an address. No name of a section comes out of plain() like that
IN_FRONT = 5  # things that stand for a section
WITH_THINGS = 60  # sections that show any


def _label(kind, fields, way: str) -> str:
    """What a way to divide things is called, or nothing for one that these fields don't allow."""
    if way == "maker":
        return said(kind.maker_label, kind) or _("Made by")
    if way == "series":
        return said(kind.series_label, kind)
    for field in fields:
        if way == f"data.{field['key']}" and field["kind"] in ("text", "choice") and not field.get("private"):
            return said(field["label"], kind)
    return ""


def ways(kind, fields) -> list[tuple[str, str]]:
    """Everything that things of a type can be divided by, to choose from."""
    found = ["maker", "series", *(f"data.{field['key']}" for field in fields)]
    return [(way, label) for way in found if (label := _label(kind, fields, way))]


@dataclass
class Section:
    key: str
    name: str
    total: int
    values: list[str]  # every way it is written
    first: list[int]  # the numbers of a few things in it
    items: list[Item] | tuple = ()

    @property
    def href(self) -> str:
        return "?" + urlencode({"part": self.key})


@kept.until_changed(most=100)
def _written(shelf: int, path: str, order: tuple[str, ...], together: bool) -> dict[str, tuple[int, list[int]]]:
    """How often each value is there, with a few of its things. Those with a picture go first.
    With *together*, what belongs with another thing of the same section isn't one of its own: see additions.py."""
    found, bases, values = {}, additions.pairs(shelf) if together else {}, {}
    if bases:
        numbers = {base for ones in bases.values() for base in ones} | set(bases)
        values = dict(Item.objects.filter(pk__in=numbers, box=None).values_list("pk", path))
    rows = Item.objects.filter(collection=shelf, box=None).order_by(*order).values_list("pk", "cover", path)
    for pk, cover, value in rows.iterator(chunk_size=5000):
        same = plain(str(value or ""))
        if any(base in values and plain(str(values[base] or "")) == same for base in bases.get(pk, ())):
            continue
        total, seen, bare = found.get(value := str(value or ""), (0, [], []))
        row = seen if cover else bare
        if len(row) < IN_FRONT:
            row.append(pk)
        found[value] = total + 1, seen, bare
    return {value: (total, [*seen, *bare][:IN_FRONT]) for value, (total, seen, bare) in found.items()}


class Sections:
    """The sections of one collection, for whoever is looking."""

    def __init__(self, shelf):
        self.shelf = shelf
        way = shelf.sections or shelf.type.sections
        self.label = _label(shelf.type, shelf.fields, way) if way else ""
        self.way, self.found = way if self.label else "", {}
        if not self.way:
            return
        self.path = way.replace(".", "__")
        names = {}
        for value, (total, first) in self._read().items():
            key = plain(value) if value else UNSAID
            names.setdefault(key, Counter())[value] += total
            one = self.found.setdefault(key, Section(key, "", 0, [], []))
            one.total += total
            one.values.append(value)
            one.first = [*one.first, *first][:IN_FRONT]
        for key, one in self.found.items():
            one.name = said(names[key].most_common(1)[0][0], shelf.type) if key != UNSAID else _("Not said")

    def _read(self):
        return _written(self.shelf.pk, self.path, ("sort_title", "pk"), bool(self.shelf.type.additions))

    def __bool__(self) -> bool:
        """Whether there is anything to choose between."""
        return len(self.found) > 1

    def __iter__(self):
        return iter(sorted(self.found.values(), key=lambda one: (one.key == UNSAID, one.name.casefold())))

    def get(self, key: str) -> Section | None:
        return self.found.get(key)

    def within(self, section: Section) -> Q:
        if section.key != UNSAID:
            return Q(**{f"{self.path}__in": section.values})
        bare = Q(**{self.path: ""})
        return bare | Q(**{f"{self.path}__isnull": True}) | Q(**{self.path: None}) if "data" in self.path else bare

    def asked(self, section: Section) -> dict[str, str]:
        """The same as a search. See facets.py."""
        return {self.way: section.key} if section.key != UNSAID else {}

    def with_things(self) -> list[Section]:
        """Every section, the first ones with a few of their things to look at."""
        found = list(self)
        numbers = [pk for one in found[:WITH_THINGS] for pk in one.first]
        things = Item.objects.defer("search_text", "private_text", "synced", "notes").in_bulk(numbers)
        for one in found:
            one.items = [things[pk] for pk in one.first if pk in things]
            for item in one.items:
                item.collection = self.shelf
        return found
