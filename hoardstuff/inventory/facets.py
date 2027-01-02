"""Things by what they hold: how many there are of each author, genre or shop, and which ones they are.

A facet is one detail to sort things into piles by, such as the author. Search narrows by facets, and
statistics count them, so both read a thing the same way and a number always leads to that many things.

This is done in Python over the things someone can see, because genres and the like are lists inside JSON,
which SQLite and MariaDB can't search with an index either. Whoever calls this decides whose things go in."""

from collections import Counter
from collections.abc import Callable, Hashable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from functools import lru_cache, partial
from operator import attrgetter
from typing import NamedTuple
from urllib.parse import urlencode

from django.utils.translation import gettext as _

from hoardstuff import seeing

from . import details
from .models import Item, _plain
from .wording import said

EVERYONE = "everyone"


@lru_cache(maxsize=65536)  # the same few names come by for every thing, on every page
def plain(text: str) -> str:
    """The same for every way of writing a name: "J. R. R. Tolkien" and "J.R.R. Tolkien" are one."""
    return _plain(text) or text.casefold()


@dataclass(frozen=True)
class Facet:
    """Thousands of things share a few values, so what a value means is only worked out once: `value` picks it from a
    thing and has to be quick, and `sort_out` says which piles that value goes in, as (key, name)."""

    key: str  # its name in an address
    label: str
    value: Callable[[Item], Hashable]
    sort_out: Callable[[Hashable], list[tuple[str, str]]]
    ordered: str = ""  # "up" or "down" when the piles have an order of their own, or else the largest comes first
    some: bool = False  # it marks only some things, so one pile that isn't all of them already splits them
    chosen: bool = False  # the values come from a list, so each one counts, also when it holds only one thing
    _known: dict = field(default_factory=dict, compare=False, repr=False)

    def piles_of(self, value) -> dict[str, str]:
        found = self._known.get(value)
        if found is None:
            found = self._known[value] = dict(self.sort_out(value))
        return found

    def read(self, item) -> dict[str, str]:
        """The piles a thing goes in, as {key: name}."""
        return self.piles_of(self.value(item))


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
def makers_in(text: str) -> list[tuple[str, str]]:
    return _names(details.split(text))


def _whose(whose):
    return [(str(whose.pk), str(whose)) if whose else (EVERYONE, _("Everyone's"))]


def _decade(year):
    return [(str(year // 10 * 10), _("%(year)ss") % {"year": year // 10 * 10})] if year else []


def _players(ends):
    """Every number of people a game can be played with."""
    try:
        least, most = int(ends[0]), int(ends[1] or ends[0])
    except TypeError, ValueError:
        return []
    return [(str(n), str(n)) for n in range(max(least, 1), min(most, 12) + 1)]


def _year(day):
    return [(str(day.year),) * 2] if day else []


def _again(more):
    """Whether there are more copies: see copies.mark()."""
    own, others = more
    return [("own", _("By the same owner"))] * own + [("others", _("By someone else too"))] * others


def _boxed(where):
    """Whether it is a box set, or in one."""
    inside, box = where
    return [("set", _("Box sets"))] if inside else [("in", _("In a box set"))] if box else []


def _bundles(kind):
    def piles(bundles):
        if bundles is None:
            return []
        return [(str(bundle.pk), bundle.name) for bundle in bundles] or [("none", str(kind.words.none))]

    return piles


def _held(kind, known, held):
    """Which bundles of a kind a thing is in. None when it can't be in any."""
    fitting = {pk for pk, shelf in known.items() if kind.fits(shelf)} if held else set()
    return lambda item: held.get(item.pk, ()) if item.collection_id in fitting else None


def _lent(late):
    return [] if late is None else [("out", _("Lent out"))] + [("late", _("Should be back"))] * late


def _marks(key: str, label: str):
    """For what a thing either is or isn't."""
    return lambda so: [(key, label)] if so else []


def _hashable(found):
    return tuple(map(str, found)) if isinstance(found, list) else found


def _data_value(key: str, having: set[int]):
    """Picks one of the fields, in the collections that still have it."""

    def value(item):
        return _hashable(item.data.get(key)) if item.collection_id in having else None

    return value


def _data_piles(found):
    return _names(found if isinstance(found, tuple) else [str(found)]) if found else []


def _chosen_piles(kind, found):
    """What was chosen from a list is shown translated, and known by its own words."""
    return [(plain(str(found)), said(str(found), kind))] if found else []


def _number_reader(key: str, having: set[int]):
    def read(item):
        value = item.data.get(key) if item.collection_id in having else None
        return value if isinstance(value, int | float) else None

    return read


def _place_piles(places):
    known = {place.pk: place for place in places}

    def piles(number):
        place = known.get(number)
        return [(str(step.pk), step.path) for step in place.trail] if place else []

    return piles


def maker_label(shelves) -> str:
    labels = {said(shelf.type.maker_label, shelf.type) for shelf in shelves}
    return labels.pop() if len(labels) == 1 and "" not in labels else _("Made by")


def _far_piles(shelves):
    from hoardstuff.tracking import progress

    words = progress.words(shelves)
    return lambda steps: [(step, words[step]) for step in steps]


def _stars(rated):
    """Halves go with the whole number below, and the range finds exact ones."""
    return [(str(int(rated)),) * 2] if rated is not None else []


def facets_of(shelves, places=(), listed=None, lent=None, asked=None, held=None) -> list[Facet]:
    """The ways to sort the things in these collections, the most telling first.

    *places* are the ones the person asking may see: anything kept elsewhere stays unsaid.
    *listed* has the lists that person made, by the number of each thing in them, and *lent* what lending.loans.out()
    says about the things that are lent out. *asked* are the collections that someone narrowed it down to, if they did:
    those decide whether a thing is called unread or unwatched. *held* has the bundles that each thing is
    in, such as decks, by kind."""
    shelves = list(shelves)
    found = {}  # key: (label, kind, collections that have it, the first type with it), for the fields of the types
    looked_for = set()  # what people look for one by one, such as a rare variety: each shows, however few have it
    for shelf in shelves:
        for spec in shelf.fields:
            if spec["kind"] in ("text", "choice", "list") and not spec.get("spans"):
                new = said(spec["label"], shelf.type), spec["kind"], set(), shelf.type
                found.setdefault(spec["key"], new)[2].add(shelf.pk)
                if spec.get("pick"):
                    looked_for.add(spec["key"])
    fields = {
        key: Facet(
            f"data.{key}", label, _data_value(key, having),
            partial(_chosen_piles, type_) if kind == "choice" else _data_piles,
            chosen=kind == "choice" or key in looked_for, some=key in looked_for,
        )
        for key, (label, kind, having, type_) in found.items()
    }  # fmt: skip
    kinds = [key for key, (_, kind, *_) in found.items() if kind == "choice"]
    lists = [key for key, (_, kind, *_) in found.items() if kind == "list"]
    listed, lent, known, of = listed or {}, lent or {}, {shelf.pk: shelf for shelf in shelves}, attrgetter
    conditions = dict(Item.Condition.choices)
    return [
        Facet("in", _("Collection"), of("collection_id"), lambda pk: [(str(pk), known[pk].name)], chosen=True),
        Facet(
            "type", _("Type"), of("collection_id"),
            lambda pk: [(known[pk].type.slug, said(known[pk].type.name, known[pk].type))], chosen=True,
        ),
        Facet("whose", _("Whose"), of("belongs_to"), _whose, chosen=True),
        Facet(
            "list", _("Your lists"), lambda i: tuple(listed.get(i.pk, ())),
            lambda lists: [(str(one.pk), one.name) for one in lists], chosen=True,
        ),
        *(
            Facet(kind.key, kind.words.many, _held(kind, known, its), _bundles(kind), chosen=True, some=True)
            for kind, its in (held or {}).items()
        ),
        Facet("far", _("How far you are"), of("far"), _far_piles(asked or shelves), chosen=True),
        Facet("stars", _("Your rating, out of 5"), of("rated"), _stars, ordered="down", chosen=True, some=True),
        *(fields.pop(key) for key in kinds),
        Facet("maker", maker_label(shelves), of("maker"), makers_in),
        *(fields.pop(key) for key in lists),
        Facet("series", _("Series"), of("series_key", "series"), lambda pair: [pair] if pair[0] else []),
        Facet("decade", _("Decade"), of("year"), _decade, ordered="down"),
        Facet(
            "players", _("Players"),
            lambda i: (_hashable(i.data.get("min_players")), _hashable(i.data.get("max_players"))),
            _players, ordered="up",
        ),
        *fields.values(),
        Facet(
            "seen", _("Seen in pictures"), of("seen"),
            lambda words: [(key.casefold(), seeing.shown(key)) for key in words], chosen=True, some=True,
        ),
        Facet("place", _("Where"), of("place_id"), _place_piles(places), chosen=True),
        Facet("store", _("Bought from"), of("store"), lambda store: _names([store])),
        Facet("got", _("Got in"), of("acquired_on"), _year, ordered="down"),
        Facet(
            "condition", _("Condition"), of("condition"), lambda one: [(one, str(conditions[one]))] if one else [],
            chosen=True,
        ),
        Facet(
            "numbered", _("Numbered"), lambda i: bool(i.data.get("print_run")), _marks("yes", _("Numbered")),
            chosen=True, some=True,
        ),
        Facet("signed", _("Signed"), of("signed"), _marks("yes", _("Signed")), chosen=True, some=True),
        Facet(
            "lent", _("Lending"), lambda i: lent[i.pk].late if i.pk in lent else None, _lent, chosen=True, some=True
        ),
        Facet("again", _("Had more than once"), of("again", "elsewhere"), _again, chosen=True, some=True),
        Facet("box", _("Box sets"), of("inside", "box_id"), _boxed, chosen=True, some=True),
        Facet(
            "seasons", _("Seasons"), of("seasons_missing"), _marks("missing", _("Some are missing")),
            chosen=True, some=True,
        ),
    ]  # fmt: skip


def ranges_of(shelves) -> list[Range]:
    found = {}
    for shelf in shelves:
        for spec in shelf.fields:
            if spec["kind"] == "number":
                new = said(spec["label"], shelf.type), said(spec.get("unit", ""), shelf.type), set()
                found.setdefault(spec["key"], new)[2].add(shelf.pk)
    return [
        Range("year", _("Year"), lambda i: i.year),
        *(Range(f"data.{key}", label, _number_reader(key, where), unit) for key, (label, unit, where) in found.items()),
        Range("rating", _("Your rating"), lambda i: i.rated),
        Range("price", _("Paid"), lambda i: i.price),
        Range("worth", _("Worth now"), lambda i: i.worth),
        Range("got", _("Got it on"), lambda i: i.acquired_on, dates=True),
    ]  # fmt: skip


def piles(items, facet: Facet) -> list[Pile]:
    """The things sorted by a facet. A pile has the name that most of its things use."""
    found, names = {}, {}
    for item in items:
        for key, name in facet.read(item).items():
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
    seen = Counter()
    for value, total in Counter(map(facet.value, items)).items():
        for pile in facet.piles_of(value).items():
            seen[pile] += total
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
            if self.between and not self._between(item):
                continue
            misses = [f.key for f in asking if not self.picked[f.key] & f.read(item).keys()]
            if not misses:
                self.items.append(item)
            elif len(misses) == 1:  # it would fit with another value of that one facet
                self._pool[misses[0]].append(item)

    def splits(self, key: str, value: str) -> bool:
        """Whether picking this, or dropping it, changes what is found."""
        facet = next(f for f in self.facets if f.key == key)
        has = {value in facet.read(item) for item in [*self.items, *self._pool[key]]}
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
