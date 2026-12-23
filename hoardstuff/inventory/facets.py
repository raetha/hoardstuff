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
from urllib.parse import urlencode

from . import copies, details, private
from .models import Item, _plain

EVERYONE = "everyone"
# What reading a thing for its facets takes. Not its notes or its text for searching.
COLUMNS = (
    "collection_id", "title", "maker", "year", "series", "series_key", "data", "owner", "place_id", "condition",
    "copies", "signed", "work_key", "identifier", "source", "source_id", "acquired_on", "store", "price",
    "sort_title", "added_at",
)  # fmt: skip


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


def _names(texts) -> list[tuple[str, str]]:
    return [(plain(text), text) for text in texts if text]


def _whose(item):
    whose = item.belongs_to
    return [(str(whose.pk), str(whose)) if whose else (EVERYONE, "Everyone's")]


def _decade(item):
    return [(str(item.year // 10 * 10), f"{item.year // 10 * 10}s")] if item.year else []


def _players(item):
    """Every number of people a game can be played with."""
    try:
        least, most = int(item.data["min_players"]), int(item.data.get("max_players") or item.data["min_players"])
    except KeyError, TypeError, ValueError:
        return []
    return [(str(n), str(n)) for n in range(max(least, 1), min(most, 12) + 1)]


def _again(item):
    """Whether there are more copies: see copies.mark()."""
    return [("own", "By the same owner")] * item.again + [("others", "By someone else too")] * item.elsewhere


def _data_reader(key: str, having: set[int]):
    """Reads one of the fields, in the collections that still have it."""

    def read(item):
        value = item.data.get(key) if item.collection_id in having else None
        return _names(str(v) for v in (value if isinstance(value, list) else [value] if value else []))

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
    return labels.pop() if len(labels) == 1 and "" not in labels else "Made by"


def _list_reader(lists: dict):
    def read(item):
        return [(str(one.pk), one.name) for one in lists.get(item.pk, ())]

    return read


def facets_of(shelves, places=(), listed=None) -> list[Facet]:
    """The ways to sort the things in these collections, the most telling first.

    *places* are the ones the person asking may see: anything kept elsewhere stays unsaid.
    *listed* has the lists that person made, by the number of each thing in them."""
    shelves = list(shelves)
    found = {}  # key: (label, kind, collections that have it), for the fields of the types
    for shelf in shelves:
        for spec in shelf.fields:
            if spec["kind"] in ("text", "choice", "list"):
                found.setdefault(spec["key"], (spec["label"], spec["kind"], set()))[2].add(shelf.pk)
    fields = {
        key: Facet(f"data.{key}", label, _data_reader(key, having), chosen=kind == "choice")
        for key, (label, kind, having) in found.items()
    }
    kinds = [key for key, (_, kind, _) in found.items() if kind == "choice"]
    lists = [key for key, (_, kind, _) in found.items() if kind == "list"]
    return [
        Facet("in", "Collection", lambda i: [(str(i.collection_id), i.collection.name)], chosen=True),
        Facet("type", "Type", lambda i: [(i.collection.type.slug, i.collection.type.name)], chosen=True),
        Facet("whose", "Whose", _whose, chosen=True),
        Facet("list", "Your lists", _list_reader(listed or {}), chosen=True),
        *(fields.pop(key) for key in kinds),
        Facet("maker", maker_label(shelves), lambda i: _names(details.split(i.maker))),
        *(fields.pop(key) for key in lists),
        Facet("series", "Series", lambda i: [(i.series_key, i.series)] if i.series_key else []),
        Facet("decade", "Decade", _decade, ordered="down"),
        Facet("players", "Players", _players, ordered="up"),
        *fields.values(),
        Facet("place", "Where", _place_reader(places), chosen=True),
        Facet("store", "Bought from", lambda i: _names([i.store])),
        Facet("got", "Got in", lambda i: [(str(i.acquired_on.year),) * 2] if i.acquired_on else [], ordered="down"),
        Facet(
            "condition", "Condition", lambda i: [(i.condition, i.get_condition_display())] if i.condition else [],
            chosen=True,
        ),
        Facet("signed", "Signed", lambda i: [("yes", "Signed")] if i.signed else [], chosen=True, some=True),
        Facet("again", "Had more than once", _again, chosen=True, some=True),
    ]  # fmt: skip


def ranges_of(shelves) -> list[Range]:
    found = {}
    for shelf in shelves:
        for spec in shelf.fields:
            if spec["kind"] == "number":
                known = found.setdefault(spec["key"], (spec["label"], spec.get("unit", ""), set()))
                known[2].add(shelf.pk)
    return [
        Range("year", "Year", lambda i: i.year),
        *(Range(f"data.{key}", label, _number_reader(key, where), unit) for key, (label, unit, where) in found.items()),
        Range("price", "Paid", lambda i: i.price),
        Range("got", "Got it on", lambda i: i.acquired_on, dates=True),
    ]  # fmt: skip


def things(items, shelves: dict, user) -> list[Item]:
    """These things, ready for facets to read, without what this person may not know. *shelves* are their
    collections, by number."""
    found = list(items.select_related("owner").only(*COLUMNS))
    for item in found:
        item.collection = shelves[item.collection_id]
    private.withhold(user, *found)
    copies.mark(found)
    return found


def piles(items, facet: Facet) -> list[Pile]:
    """The things sorted by a facet. A pile has the name that most of its things use."""
    found, names = {}, {}
    for item in items:
        for key, name in dict(facet.read(item)).items():
            found.setdefault(key, Pile(key, name)).items.append(item)
            names.setdefault(key, Counter())[name] += 1
    for key, pile in found.items():
        pile.name = names[key].most_common(1)[0][0]
    if facet.ordered:
        return sorted(found.values(), key=lambda pile: int(pile.key), reverse=facet.ordered == "down")
    return sorted(found.values(), key=lambda pile: (-pile.total, pile.name.casefold()))


def telling(facet: Facet, found: list[Pile]) -> bool:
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
    href: str
    key: str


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
        for item in items:
            if not self._between(item):
                continue
            misses = [
                f.key for f in facets if self.picked[f.key] and not self.picked[f.key] & dict(f.read(item)).keys()
            ]
            if not misses:
                self.items.append(item)
            elif len(misses) == 1:  # it would fit with another value of that one facet
                self._pool[misses[0]].append(item)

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

    def _choice(self, facet: Facet, pile: Pile) -> Choice:
        on = pile.key in self.picked[facet.key]
        href = self.address(without=[(facet.key, pile.key)]) if on else self.address(**{facet.key: pile.key})
        return Choice(pile.name, pile.total, on, href, pile.key)

    def choices(self) -> list[tuple[Facet, list[Choice]]]:
        """Every facet that splits these things, with what else could be picked."""
        shown = []
        for facet in self.facets:
            found = piles([*self.items, *self._pool[facet.key]], facet)
            splits = facet.some and len(found) == 1 and found[0].total < len(self.items)
            if self.picked[facet.key] or splits or telling(facet, found):
                shown.append((facet, [self._choice(facet, pile) for pile in found]))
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
            says = f"{low} to {high}" if low is not None and high is not None else ""
            says = says or (f"from {low}" if low is not None else f"up to {high}")
            ends = [(f"{end}.{r.key}", self.asked.get(f"{end}.{r.key}", "")) for end in ("from", "to")]
            shown.append((f"{r.label}: {says} {r.unit}".strip(), self.address(without=ends)))
        return shown
