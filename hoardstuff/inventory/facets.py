"""Things by what they hold: how many there are of each author, genre or shop, and which ones they are.

A facet is one detail to sort things into piles by, such as the author. Search narrows by facets, and
statistics count them, so both read a thing the same way and a number always leads to that many things.

This is done in Python over the things someone can see, because genres and the like are lists inside JSON,
which SQLite and MariaDB can't search with an index either. Whoever calls this decides whose things go in."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import NamedTuple
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.utils.translation import gettext as _

from . import copies, details, private, seasons, values
from .models import Item, _plain
from .wording import said

EVERYONE = "everyone"
# What reading a thing for its facets takes. Not its notes or its text for searching.
COLUMNS = (
    "collection_id", "title", "maker", "year", "series", "series_number", "series_key", "series_place", "data", "owner",
    "place_id", "condition",
    "copies", "signed", "work_key", "identifier", "source", "source_id", "acquired_on", "store", "price",
    "value", "sort_title", "added_at", "box_id",
)  # fmt: skip


@lru_cache(maxsize=65536)  # the same few names come by for every thing, on every page
def plain(text: str) -> str:
    """The same for every way of writing a name: "J. R. R. Tolkien" and "J.R.R. Tolkien" are one."""
    return _plain(text) or text.casefold()


@dataclass(frozen=True)
class Facet:
    key: str  # its name in an address
    label: str
    read: Callable[[Item], list[tuple[str, str]]]  # the piles a thing goes in, as (key, name)
    ordered: str = ""  # "up" or "down" when the piles have an order of their own, or else the largest comes first
    some: bool = False  # it marks only some things, so one pile that isn't all of them already splits them
    chosen: bool = False  # the values come from a list, so each one counts, also when it holds only one thing


@dataclass(frozen=True)
class Range:
    """A number or date to find things between two values of."""

    key: str
    label: str
    read: Callable[[Item], object]
    unit: str = ""
    dates: bool = False


@dataclass
class Pile:
    key: str
    name: str
    items: list = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.items)


class Tally(NamedTuple):
    """A pile without its things."""

    key: str
    name: str
    total: int


def _names(texts) -> list[tuple[str, str]]:
    return [(plain(text), text) for text in texts if text]


@lru_cache(maxsize=65536)
def _makers(text: str) -> list[tuple[str, str]]:
    return _names(details.split(text))


def _whose(item):
    whose = item.belongs_to
    return [(str(whose.pk), str(whose)) if whose else (EVERYONE, _("Everyone's"))]


def _decade(item):
    return [(str(item.year // 10 * 10), _("%(year)ss") % {"year": item.year // 10 * 10})] if item.year else []


def _players(item):
    """Every number of people a game can be played with."""
    try:
        least, most = int(item.data["min_players"]), int(item.data.get("max_players") or item.data["min_players"])
    except KeyError, TypeError, ValueError:
        return []
    return [(str(n), str(n)) for n in range(max(least, 1), min(most, 12) + 1)]


def _again(item):
    """Whether there are more copies: see copies.mark()."""
    return [("own", _("By the same owner"))] * item.again + [("others", _("By someone else too"))] * item.elsewhere


def _boxed(item):
    """Whether it is a box set, or in one. things() finds out."""
    return [("set", _("Box sets"))] if item.inside else [("in", _("In a box set"))] if item.box_id else []


def _data_reader(key: str, having: set[int], chosen: bool):
    """Reads one of the fields, in the collections that still have it. What was *chosen* from a list is shown
    translated, and known by its own words."""

    def read(item):
        value = item.data.get(key) if item.collection_id in having else None
        if not value:
            return []
        if chosen:
            return [(plain(str(value)), said(str(value)))]
        return _names([str(v) for v in value] if isinstance(value, list) else [str(value)])

    return read


def _number_reader(key: str, having: set[int]):
    def read(item):
        value = item.data.get(key) if item.collection_id in having else None
        return value if isinstance(value, int | float) else None

    return read


def _place_reader(places):
    known = {place.pk: place for place in places}

    def read(item):
        place = known.get(item.place_id)
        return [(str(step.pk), step.path) for step in place.trail] if place else []

    return read


def maker_label(shelves) -> str:
    labels = {shelf.type.maker_label for shelf in shelves}
    return said(labels.pop()) if len(labels) == 1 and "" not in labels else _("Made by")


def _list_reader(lists: dict):
    def read(item):
        return [(str(one.pk), one.name) for one in lists.get(item.pk, ())]

    return read


def _lent_reader(lent: dict):
    def read(item):
        found = lent.get(item.pk)
        return [("out", _("Lent out"))] * bool(found) + [("late", _("Should be back"))] * bool(found and found.late)

    return read


def _far_reader(shelves):
    from hoardstuff.tracking import progress

    words = progress.words(shelves)
    return lambda item: [(step, words[step]) for step in item.far]


def _stars(item):
    """Halves go with the whole number below, and the range finds exact ones."""
    return [(str(int(item.rated)),) * 2] if item.rated is not None else []


def facets_of(shelves, places=(), listed=None, lent=None, asked=None) -> list[Facet]:
    """The ways to sort the things in these collections, the most telling first.

    *places* are the ones the person asking may see: anything kept elsewhere stays unsaid.
    *listed* has the lists that person made, by the number of each thing in them, and *lent* what lending.loans.out()
    says about the things that are lent out. *asked* are the collections that someone narrowed it down to, if they did:
    those decide whether a thing is called unread or unwatched."""
    shelves = list(shelves)
    found = {}  # key: (label, kind, collections that have it), for the fields of the types
    for shelf in shelves:
        for spec in shelf.fields:
            if spec["kind"] in ("text", "choice", "list") and not spec.get("spans"):
                found.setdefault(spec["key"], (said(spec["label"]), spec["kind"], set()))[2].add(shelf.pk)
    fields = {
        key: Facet(f"data.{key}", label, _data_reader(key, having, kind == "choice"), chosen=kind == "choice")
        for key, (label, kind, having) in found.items()
    }
    kinds = [key for key, (_, kind, _) in found.items() if kind == "choice"]
    lists = [key for key, (_, kind, _) in found.items() if kind == "list"]
    return [
        Facet("in", _("Collection"), lambda i: [(str(i.collection_id), i.collection.name)], chosen=True),
        Facet("type", _("Type"), lambda i: [(i.collection.type.slug, said(i.collection.type.name))], chosen=True),
        Facet("whose", _("Whose"), _whose, chosen=True),
        Facet("list", _("Your lists"), _list_reader(listed or {}), chosen=True),
        Facet("far", _("How far you are"), _far_reader(asked or shelves), chosen=True),
        Facet("stars", _("Your rating, out of 5"), _stars, ordered="down", chosen=True, some=True),
        *(fields.pop(key) for key in kinds),
        Facet("maker", maker_label(shelves), lambda i: _makers(i.maker)),
        *(fields.pop(key) for key in lists),
        Facet("series", _("Series"), lambda i: [(i.series_key, i.series)] if i.series_key else []),
        Facet("decade", _("Decade"), _decade, ordered="down"),
        Facet("players", _("Players"), _players, ordered="up"),
        *fields.values(),
        Facet("place", _("Where"), _place_reader(places), chosen=True),
        Facet("store", _("Bought from"), lambda i: _names([i.store])),
        Facet("got", _("Got in"), lambda i: [(str(i.acquired_on.year),) * 2] if i.acquired_on else [], ordered="down"),
        Facet(
            "condition", _("Condition"), lambda i: [(i.condition, i.get_condition_display())] if i.condition else [],
            chosen=True,
        ),
        Facet("signed", _("Signed"), lambda i: [("yes", _("Signed"))] if i.signed else [], chosen=True, some=True),
        Facet("lent", _("Lending"), _lent_reader(lent or {}), chosen=True, some=True),
        Facet("again", _("Had more than once"), _again, chosen=True, some=True),
        Facet("box", _("Box sets"), _boxed, chosen=True, some=True),
        Facet(
            "seasons", _("Seasons"), lambda i: [("missing", _("Some are missing"))] if i.seasons_missing else [],
            chosen=True, some=True,
        ),
    ]  # fmt: skip


def ranges_of(shelves) -> list[Range]:
    found = {}
    for shelf in shelves:
        for spec in shelf.fields:
            if spec["kind"] == "number":
                known = found.setdefault(spec["key"], (said(spec["label"]), said(spec.get("unit", "")), set()))
                known[2].add(shelf.pk)
    return [
        Range("year", _("Year"), lambda i: i.year),
        *(Range(f"data.{key}", label, _number_reader(key, where), unit) for key, (label, unit, where) in found.items()),
        Range("rating", _("Your rating"), lambda i: i.rated),
        Range("price", _("Paid"), lambda i: i.price),
        Range("worth", _("Worth now"), lambda i: i.worth),
        Range("got", _("Got it on"), lambda i: i.acquired_on, dates=True),
    ]  # fmt: skip


def things(items, shelves: dict, user) -> list[Item]:
    """These things, ready for facets to read, without what this person may not know. *shelves* are their
    collections, by number."""
    from hoardstuff.tracking import progress

    found = list(items.only(*COLUMNS))
    owners = get_user_model().objects.in_bulk({item.owner_id for item in found} - {None})
    boxed = Item.objects.filter(box__isnull=False, collection__in=list(shelves)).order_by()
    boxes = set(boxed.values_list("box_id", flat=True).distinct())
    for item in found:
        item.collection = shelves[item.collection_id]
        item.owner = owners.get(item.owner_id)
        item.inside = int(item.pk in boxes)  # that it has any is enough here
    private.withhold(user, *found)
    values.tell(user, *found)
    copies.mark(found)
    seasons.mark(found)
    progress.tell(user, found)
    return found


def piles(items, facet: Facet) -> list[Pile]:
    """The things sorted by a facet. A pile has the name that most of its things use."""
    found, names = {}, {}
    for item in items:
        for key, name in dict(facet.read(item)).items():
            pile = found.get(key)
            if pile is None:
                pile = found[key] = Pile(key, name)
                names[key] = Counter()
            pile.items.append(item)
            names[key][name] += 1
    for key, pile in found.items():
        pile.name = names[key].most_common(1)[0][0]
    return _in_order(facet, list(found.values()))


def tally(items, facet: Facet) -> list[Tally]:
    """The same piles as piles(), only counted, which is quicker."""
    read, seen = facet.read, Counter()
    for item in items:
        if found := read(item):
            seen.update(found if len(found) == 1 else dict(found).items())
    found = {}
    for (key, name), total in seen.items():
        known = found.get(key)
        if known is None:
            found[key] = [name, total, total]  # its name so far, how many use that, how many there are
            continue
        known[2] += total
        if total > known[1]:
            known[:2] = name, total
    return _in_order(facet, [Tally(key, name, total) for key, (name, _, total) in found.items()])


def _in_order(facet: Facet, found: list) -> list:
    if facet.ordered:
        return sorted(found, key=lambda pile: int(pile.key), reverse=facet.ordered == "down")
    return sorted(found, key=lambda pile: (-pile.total, pile.name.casefold()))


def telling(facet: Facet, found: list) -> bool:
    """Whether the piles say anything. When every thing has a value of its own, such as a catalogue number,
    they don't."""
    return len(found) > 1 and (facet.chosen or bool(facet.ordered) or any(pile.total > 1 for pile in found))


# ---- narrowing


def _bound(text: str, dates: bool):
    try:
        value = date.fromisoformat(text) if dates else Decimal(text)
    except ValueError, InvalidOperation:
        return None
    return value if dates or value.is_finite() else None


@dataclass
class Choice:
    """A pile someone can pick, with where picking it, or dropping it again, leads."""

    name: str
    total: int
    on: bool
    key: str
    facet: Facet
    page: Narrowed

    @property
    def href(self) -> str:
        """Only worked out for the ones that are shown."""
        if self.on:
            return self.page.address(without=[(self.facet.key, self.key)])
        return self.page.address(**{self.facet.key: self.key})


class Narrowed:
    """The things that fit what an address asks for. *asked* is its query, such as request.GET.

    Two values of one facet mean either of them, two facets mean both."""

    def __init__(self, items, facets: list[Facet], ranges: list[Range], asked):
        self.asked, self.facets, self.ranges = asked, facets, ranges
        self.picked = {f.key: set(asked.getlist(f.key)) - {""} for f in facets}
        self.between = {}
        for r in ranges:
            low, high = (_bound(asked.get(f"{end}.{r.key}", ""), r.dates) for end in ("from", "to"))
            if low is not None or high is not None:
                self.between[r.key] = (low, high)
        self.items, self._pool = [], {f.key: [] for f in facets}
        asking = [f for f in facets if self.picked[f.key]]
        for item in items:
            if not self._between(item):
                continue
            misses = [f.key for f in asking if not self.picked[f.key] & dict(f.read(item)).keys()]
            if not misses:
                self.items.append(item)
            elif len(misses) == 1:  # it would fit with another value of that one facet
                self._pool[misses[0]].append(item)

    def splits(self, key: str, value: str) -> bool:
        """Whether picking this, or dropping it, changes what is found."""
        facet = next(f for f in self.facets if f.key == key)
        has = {value in dict(facet.read(item)) for item in [*self.items, *self._pool[key]]}
        return len(has) == 2

    def _between(self, item) -> bool:
        for r in self.ranges:
            low, high = self.between.get(r.key, (None, None))
            if low is None and high is None:
                continue
            value = r.read(item)
            if value is None or (low is not None and value < low) or (high is not None and value > high):
                return False
        return True

    def address(self, *, without=(), **more) -> str:
        """This query again, with something taken out or put in. Goes back to the first page."""
        pairs = [(k, v) for k, vs in self.asked.lists() for v in vs if v and k != "page" and (k, v) not in without]
        return "?" + urlencode([*pairs, *more.items()])

    def choices(self, *, only_picked: bool = False) -> list[tuple[Facet, list[Choice]]]:
        """Every facet that splits these things, with what else could be picked."""
        shown = []
        for facet in self.facets:
            if only_picked and not self.picked[facet.key]:
                continue
            found, picked = tally([*self.items, *self._pool[facet.key]], facet), self.picked[facet.key]
            splits = facet.some and len(found) == 1 and found[0].total < len(self.items)
            if picked or splits or telling(facet, found):
                shown.append((facet, [Choice(p.name, p.total, p.key in picked, p.key, facet, self) for p in found]))
        return shown

    def chips(self, choices) -> list[tuple[str, str]]:
        """What the things are narrowed by, as (text, address without it)."""
        shown = []
        if words := self.asked.get("q", "").strip():
            shown.append((f"“{words}”", self.address(without=[("q", self.asked["q"])])))
        for facet, found in choices:
            names = {choice.key: choice.name for choice in found}
            for key in sorted(self.picked[facet.key]):
                shown.append((f"{facet.label}: {names.get(key, key)}", self.address(without=[(facet.key, key)])))
        for r in self.ranges:
            if r.key not in self.between:
                continue
            low, high = self.between[r.key]
            if low is None:
                says = _("up to %(high)s")
            else:
                says = _("from %(low)s") if high is None else _("%(low)s to %(high)s")
            says %= {"low": low, "high": high}
            ends = [(f"{end}.{r.key}", self.asked.get(f"{end}.{r.key}", "")) for end in ("from", "to")]
            shown.append((f"{r.label}: {says} {r.unit}".strip(), self.address(without=ends)))
        return shown
