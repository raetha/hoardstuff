"""Coin books and stamp books: a place for each coin or stamp someone wants, filled by what they have.

A book is one that comes with HoardStuff (printed_books.py) or lines that someone wrote, which are read the same way.
Nothing says which coin is in which place. It is worked out when a page asks, from what each coin says it is, so a
coin fills its place in every book it belongs in, and leaves it when it is sold. One that fits but doesn't say
enough, such as a 1921 dollar without a name, is offered as `unsure` instead of being guessed at."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from functools import cached_property, lru_cache
from typing import NamedTuple

from django.contrib.auth import get_user_model
from django.utils import timezone
from django.utils.translation import gettext as _

from hoardstuff import kept, lookup

from . import printed_books
from .access import shelve, shelves_of
from .facets import plain
from .models import ADDS, Collection, Item
from .series import Layout, spot_of
from .wording import said

MOST = 1500  # places in one book
LONGEST = 200  # letters of a line, and of a title, that are looked at

COUNTRIES = {
    "us": ("usa", "unitedstates", "unitedstatesofamerica", "america"),
    "uk": ("gb", "greatbritain", "unitedkingdom", "britain", "england"),
    "germany": ("deutschland", "federalrepublicofgermany"),
    "vaticancity": ("vatican", "vaticancitystate", "holysee"),
    "netherlands": ("thenetherlands", "holland"),
}
_COUNTRY = {other: name for name, others in COUNTRIES.items() for other in others}
# What people call a face value.
VALUES = {
    "penny": "1cent", "cent": "1cent", "nickel": "5cent", "dime": "10cent", "quarter": "25cent",
    "quarterdollar": "25cent", "half": "50cent", "halfdollar": "50cent", "dollar": "100cent", "silverdollar": "100cent",
}  # fmt: skip
IN_TITLE = re.compile(r"\b(half dollar|quarter|dime|nickel|penny|cent|dollar)\b")
NUMBERS = {
    "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "twenty": 20, "twenty five": 25, "fifty": 50, "half": 0.5,
}  # fmt: skip
AMOUNT = re.compile(
    rf"(?P<sign>[$€])?\s?\b(?P<number>\d{{1,6}}(?:[.,]\d{{1,2}})?|{'|'.join(sorted(NUMBERS, key=len, reverse=True))})"
    r"[\s-]?(?P<unit>[$€¢]|(?:euro ?)?cents?\b|cts?\b|c\b|euros?\b|dollars?\b|[^\W\d_]+)?"
)
MINTS = {
    "philadelphia": "P", "denver": "D", "sanfrancisco": "S", "westpoint": "W", "neworleans": "O", "carsoncity": "CC",
}  # fmt: skip
US_MARKS = ("P", "D", "S", "W", "O", "CC")


# ---- what a coin says it is


@lru_cache(maxsize=4096)
def country(text: str) -> str:
    key = plain(text) if text else ""
    return _COUNTRY.get(key, key)


@lru_cache(maxsize=4096)
def value(text: str) -> str:
    """The same for "25 cents", "25¢", "$0.25" and "Quarter"."""
    if not text:
        return ""
    if known := VALUES.get(plain(text)):
        return known
    found = AMOUNT.search(text.casefold()[:LONGEST])
    if not found or not (unit := found["unit"] or found["sign"]):
        return plain(text)
    number = float(NUMBERS.get(found["number"]) or found["number"].replace(",", "."))
    unit = "cent" if unit in ("¢", "c", "ct", "cts") or "cent" in unit else unit
    unit = {"$": "dollar", "€": "euro"}.get(unit, unit).removesuffix("s")
    if unit == "dollar" or unit == "euro" and number < 1:
        number, unit = number * 100, "cent"
    return f"{number:g}{unit}"


def _value_in(title: str) -> str:
    found = AMOUNT.search(title)
    if found and found["unit"] and re.match(r"[$€¢]|(euro ?)?cent|euro|dollar", found["unit"]):
        return value(found[0])
    named = IN_TITLE.search(title)
    return value(named[0]) if named else ""


@lru_cache(maxsize=8192)
def _words(text: str) -> str:
    """The letters and digits of a title or a variety, with the ways that collectors write some of them made one."""
    text = text.casefold().replace("ʻ", "")
    text = re.sub(r"\b(double die|dd[or])\b", "doubled die", text)
    text = re.sub(r"\btype ii\b", "type 2", re.sub(r"\btype i\b", "type 1", text))
    text = re.sub(r"\bthree\b", "3", text).replace("legged", "legs")
    over = re.sub(r"(\d)/\d{0,3}(\d)\b", r"\1 over \2", text)
    over = re.sub(r"\b([a-z])/([a-z])\b", r"\1 over \2", over)
    return plain(text) if over == text else f"{plain(text)}|{plain(over)}"


@dataclass(frozen=True)
class Facts:
    """What tells where a coin or a stamp belongs."""

    country: str
    value: str
    year: int | None
    mint: str  # as it is on the coin, so empty for none
    words: str
    number: str
    title: str
    coin: bool  # and not a banknote or a medal

    @classmethod
    def of(cls, item) -> Facts:
        data, title = item.data, item.title[:LONGEST]
        year, mint = item.year, str(data.get("mint_mark") or "").strip()
        dated = re.search(r"\b(1[5-9]\d\d|20\d\d)(?:[- ]?([A-Z]|CC)\b)?", title)
        if dated and year in (None, int(dated[1])):
            year, mint = int(dated[1]), mint or dated[2] or ""
        told = (title, data.get("variety"), item.series, data.get("material"))
        return cls(
            country=country(item.maker),
            value=value(str(data.get("face_value") or "")) or _value_in(title.casefold()),
            year=year,
            mint=MINTS.get(plain(mint), mint.upper()) if mint else "",
            words=_words(" , ".join(str(text)[:LONGEST] for text in told if text)),
            number=_number(str(data.get("catalogue_number") or "")),
            title=plain(title),
            coin=data.get("kind") in (None, "", "Coin"),
        )


def _number(text: str) -> str:
    """Only the number itself: "Scott 120" and "120" are one, since a book goes by one catalogue."""
    return plain(text.split()[-1]) if text.split() else ""


# ---- the places in a book


@dataclass(frozen=True)
class Slot:
    label: str
    year: int | None = None
    mint: str = ""  # empty for a coin without a mark
    marked: bool = False  # it is on the coin, also when it is a P
    variety: str = ""
    title: str = ""  # its design, or what a stamp is called
    face_value: str = ""
    maker: str = ""
    number: str = ""  # in a catalogue
    beside: bool = False  # a rarity: shown after the book, and not counted
    guessed: bool = False  # it follows from the years before it, and nobody checked yet that it was made

    @cached_property
    def wanted(self) -> str:
        """Its variety, as it is looked for in Facts.words."""
        return _words(self.variety).partition("|")[0]

    @cached_property
    def key(self) -> str:
        """What it is known by when someone leaves it out."""
        parts = (str(self.year or ""), self.mint, self.variety, self.title, self.face_value, self.maker, self.number)
        return "|".join(plain(part) if part else "" for part in parts)[:300]


def _coins(line: str, us: bool, marked_from: int | None, today: int) -> list[Slot]:
    head, title, face_value, maker = [part.strip() for part in [*line.split("|"), "", "", ""][:4]]
    dated = re.match(r"(\d{3,4})(?:\s?[-–]\s?(\d{4}\b|today\b))?", head, re.IGNORECASE)
    if not dated:
        return [Slot(title or head, title=title or head, face_value=face_value, maker=maker)]
    first, last, rest = int(dated[1]), dated[2] or dated[1], head[dated.end() :]
    last = today if last.casefold() == "today" else int(last)
    on_it = re.match(r"\s?[-–]\s?([A-Za-z]{1,2})\b", rest)
    marks, rest = ([on_it[1].upper()], rest[on_it.end() :]) if on_it else ([], rest)
    tokens = rest.replace(",", " ").split()
    while not on_it and tokens and (tokens[0] in US_MARKS if us else re.fullmatch(r"[A-Z]{1,2}", tokens[0])):
        marks.append(tokens.pop(0))
    variety = " ".join(rest.split() if on_it else tokens)
    found = []
    for year in range(first, min(last, first + MOST) + 1):
        for mark in marks or [""]:
            plain_p = us and mark == "P" and not on_it
            marked = bool(mark) and not (plain_p and (marked_from is None or not marked_from or year < marked_from))
            label = f"{year}-{mark}" if marked or plain_p and marked_from is None else str(year)
            found.append(
                Slot(
                    " ".join(filter(None, (label, variety))), year=year, mint="" if us and mark == "P" else mark,
                    marked=marked, variety=variety, title=title, face_value=face_value, maker=maker,
                )
            )  # fmt: skip
    return found


def _stamps(line: str) -> list[Slot]:
    if several := re.fullmatch(r"#?\s?(\d{1,6})\s?[-–]\s?(\d{1,6})", line):
        first, last = int(several[1]), int(several[2])
        return [Slot(str(n), number=str(n)) for n in range(first, min(last, first + MOST) + 1)]
    if dated := re.fullmatch(r"(1[89]\d\d|20\d\d)\s+(\D.*)", line):
        return [Slot(dated[2], year=int(dated[1]), title=dated[2])]
    if numbered := re.fullmatch(r"#?\s?([A-Za-z]{0,3}\d{1,6}[A-Za-z]{0,3})(?:\s+(.*))?", line):
        return [Slot(" ".join(filter(None, numbered.groups())), number=numbered[1], title=numbered[2] or "")]
    return [Slot(line, title=line)]


@lru_cache(maxsize=200)
def _read(lines: str, stamps: bool, us: bool, marked_from: int | None, checked: int, today: int) -> tuple[Slot, ...]:
    found = {}
    for line in lines.splitlines():
        text = line.strip()[:LONGEST]
        beside, text = text.startswith("?"), text.removeprefix("?").strip()
        if text:
            # Several years in one line, as in "1980 S, 1981 S", are a place each.
            parts = [text] if stamps or "|" in text else re.split(r"\s*[,;]\s*(?=\d{4}\b)", text)
            asked = _stamps(text) if stamps else [s for part in parts for s in _coins(part, us, marked_from, today)]
            for slot in asked:
                guessed = bool(checked and slot.year and slot.year > checked)
                slot = replace(slot, beside=beside or guessed, guessed=guessed)
                found.setdefault(slot.key, slot)
        if len(found) >= MOST:
            break
    slots = list(found.values())[:MOST]
    if not stamps:
        slots.sort(key=lambda slot: slot.year or 0)
    return tuple(slots)


def read(
    lines: str, *, stamps: bool = False, us: bool = False, marked_from: int | None = None, checked: int = 0
) -> tuple[Slot, ...]:
    """The places that these lines ask for, each once: by year, and otherwise as they were written.

    *marked_from* is only known for our own books, and so is *checked*, the last year that is sure: see
    printed_books.py."""
    return _read(lines, stamps, us, marked_from, checked, timezone.localdate().year)


@dataclass(frozen=True)
class Design:
    """What a book has places for, whoever's it is."""

    slots: tuple[Slot, ...]
    maker: str = ""
    face_value: str = ""
    coin: str = ""  # what a new one is called
    known_by: tuple[str, ...] = ()
    printed: printed_books.Printed | None = None

    @cached_property
    def by_year(self) -> dict[int | None, list[int]]:
        found = defaultdict(list)
        for at, slot in enumerate(self.slots):
            found[slot.year].append(at)
        return dict(found)

    @cached_property
    def with_marks(self) -> bool:
        return any(slot.mint or slot.marked for slot in self.slots)

    @cached_property
    def one_kind(self) -> tuple[str, str]:
        """The country and face value of all of it. Empty where places have their own."""
        maker = "" if any(slot.maker for slot in self.slots) else country(self.maker)
        return maker, "" if any(slot.face_value for slot in self.slots) else value(self.face_value)

    @cached_property
    def rivals(self) -> dict[int, set[str]]:
        """By year, the names of other coins with the same face value, such as the Peace dollar of 1921."""
        found = defaultdict(set)
        for other in printed_books.BOOKS if self.printed and self.face_value else ():
            if other != self.printed and (other.maker, value(other.face_value)) == (self.maker, value(self.face_value)):
                for slot in design_of(other).slots:
                    found[slot.year] |= {_words(name) for name in (*other.known_by, slot.title) if name}
        mine = {_words(name) for name in self.known_by}
        return {year: names - mine for year, names in found.items()}

    def places_of(self, facts: Facts) -> tuple[list[int], bool]:
        """Where something goes, as places in `slots`, and whether it might belong here but doesn't say enough."""
        if self.printed and not facts.coin:
            return [], False
        # Most things aren't for this book at all, which is seen without looking at its places.
        if any(
            wanted and has and wanted != has
            for wanted, has in zip(self.one_kind, (facts.country, facts.value), strict=True)
        ):
            return [], False
        near = [at for year in {facts.year, None} for at in self.by_year.get(year, ())]
        near = [at for at in near if self._same(self.slots[at], facts) is not False]
        if not near:
            return [], False
        named = [at for at in near if self._names(at, near, facts)]
        sure = [at for at in named if self._same(self.slots[at], facts)]
        says = {at: wanted for at in sure if (wanted := self.slots[at].wanted) and wanted in facts.words}
        rare = [at for at in says if says[at] == max(says.values(), key=len)]  # "7 over 8 feathers", not "8 feathers"
        found = rare or [at for at in sure if not self.slots[at].variety]
        mine = any(_words(name) in facts.words for name in self.known_by)
        others = self.rivals.get(facts.year, set())
        another = not mine and any(name in facts.words for name in others)
        if found and (mine or not others or self.slots[found[0]].title):
            return found, False
        if another or self.printed and not (mine or facts.value):
            return [], False
        asks = near if self.printed else named
        return [], any(self.slots[at].year and not self.slots[at].beside for at in asks)

    def _same(self, slot: Slot, facts: Facts) -> bool | None:
        """Whether its country, face value and mint are right. None when it doesn't say."""
        sure = True
        for wanted, has in (
            (country(slot.maker or self.maker), facts.country),
            (value(slot.face_value or self.face_value), facts.value),
        ):
            if wanted and has and wanted != has:
                return False
            sure = sure and (not wanted or bool(has))
        if slot.number:
            if facts.number:
                return (sure or None) if facts.number == _number(slot.number) else False
            return bool(slot.title) and plain(slot.title) == facts.title and (sure or None)
        if self.with_marks and slot.year:
            mint = "" if facts.mint == "P" and country(slot.maker or self.maker) == "us" else facts.mint
            if mint != slot.mint:
                return False
            # Without a P where there should be one, someone may not have looked for the mark at all.
            sure = sure and (facts.mint == "P" or not (slot.marked and not slot.mint))
        return sure or None

    def _names(self, at: int, near: list[int], facts: Facts) -> bool:
        """Whether it is of this place's design, where there are several."""
        slot = self.slots[at]
        if not slot.title or slot.number or slot.title == slot.face_value:
            return True
        words = facts.words.replace("washingtonquarter", "quarter")
        bare = re.sub(r" (nickel|dime|quarter|half dollar)$", "", slot.title)
        if _words(slot.title) in words or _words(bare) in words:
            return True
        last = slot.title.split()[-1]
        alone = Counter(self.slots[one].title.split()[-1] for one in near if self.slots[one].title)
        titles = {self.slots[one].title for one in near if self.slots[one].title.split()[-1:] == [last]}
        return len(last) > 3 and bool(alone[last]) and len(titles) == 1 and _words(last) in words


def design_of(printed: printed_books.Printed) -> Design:
    return _design_of(printed, timezone.localdate().year)


@lru_cache(maxsize=100)
def _design_of(printed: printed_books.Printed, today: int) -> Design:
    us = printed.maker == printed_books.US
    slots = read(printed.lines, us=us, marked_from=printed.marked_from, checked=printed_books.CHECKED)
    return Design(slots, printed.maker, printed.face_value, printed.coin, printed.known_by, printed)


def design(book) -> Design:
    """What is in a coin book or stamp book, a bundle of the kind bundles.kinds.BOOK."""
    if printed := printed_books.by_key().get(book.says("printed")):
        return design_of(printed)
    stamps = book.collection.type.has.places == "stamps"
    slots = read(book.says("lines"), stamps=stamps, us=country(book.says("maker")) == "us")
    return Design(slots, book.says("maker"), book.says("face_value"), book.name)


def name_of(book) -> str:
    """What it is called: ours in the language of whoever looks."""
    printed = printed_books.by_key().get(book.says("printed"))
    return _(printed.name) if printed else book.name


# ---- who has what


@dataclass
class Laid:
    """One book, laid out for the person who looks."""

    name: str
    design: Design
    layout: Layout
    unsure: list = field(default_factory=list)  # things here that may belong in it, but don't say enough
    book: object = None  # its bundle, unless nobody started it yet

    @property
    def percent(self) -> int:
        return self.layout.had * 100 // self.layout.total if self.layout.total else 0

    def pages(self) -> list[tuple[str, list]]:
        """The places with a heading above each group, and the rarities last."""
        found, rare, new = {}, [], []
        for spot in self.layout.spots:
            slot = spot.slot
            if slot.guessed:
                new.append(spot)
                continue
            if slot.beside:
                rare.append(spot)
                continue
            if slot.maker:
                heading = said(slot.maker)
            elif slot.title and slot.year:
                heading = str(slot.year)
            else:
                heading = _("%(year)ss") % {"year": slot.year // 10 * 10} if slot.year else ""
            found.setdefault(heading, []).append(spot)
        if new:
            found[_("Newer than this book")] = new
        return [*found.items(), *([(_("Rare varieties and errors"), rare)] if rare else [])]


class Row(NamedTuple):
    """What is read of a coin or stamp to find its places."""

    pk: int
    owner_id: int | None
    title: str
    maker: str
    year: int | None
    series: str
    data: dict


@dataclass(frozen=True)
class Held:
    """A coin or stamp that someone has, while looking for its places. *show* gets the ones a page needs whole."""

    pk: int
    collection_id: int
    belongs_to: object  # as Item.belongs_to


@kept.until_changed(most=50)
def _held(shelf: int) -> dict[Facts, list[Held]]:
    """What is in a collection, by what it says it is: someone with thousands of coins has many of the same."""
    collection = Collection.objects.select_related("owner").get(pk=shelf)
    usual = None if collection.joint else collection.owner
    rows = Item.objects.filter(collection=shelf).order_by("sort_title", "pk").values_list(*Row._fields)
    rows = [Row(*row) for row in rows]
    owners = get_user_model().objects.in_bulk({row.owner_id for row in rows} - {None})
    alike = defaultdict(list)
    for row in rows:
        alike[Facts.of(row)].append(Held(row.pk, shelf, owners.get(row.owner_id) or usual))
    return dict(alike)


def lay_out(user, shelf, books) -> list[Laid]:
    """What is in these books and what is missing, as far as this person may know. *books* are bundles, or
    the ones that come with HoardStuff. What fills the places is Held: see *show*."""
    shelves = shelves_of(user, type=shelf.type_id) | {shelf.pk: shelf}
    alike = defaultdict(list)
    for each in shelves:
        for facts, held in _held(each).items():
            alike[facts] += held
    adds = shelf.role_of(user) in ADDS
    found = []
    for book in books:
        row = None if isinstance(book, printed_books.Printed) else book
        each = design(row) if row else design_of(book)
        placed, unsure = defaultdict(list), []
        for facts, held in alike.items():
            places, perhaps = each.places_of(facts)
            for at in places:
                placed[at] += held
            if perhaps:
                unsure += [one for one in held if one.collection_id == shelf.pk]
        left_out, spots = set(row.data.get("left_out", ())) if row else set(), []
        for at, slot in enumerate(each.slots):
            member = lookup.Member(_titled(slot), source_id=slot.key, date=str(slot.year or ""), beside=slot.beside)
            spot = spot_of(user, shelf, adds, member, placed.get(at, []), slot.key in left_out)
            spot.slot = slot
            spots.append(spot)
        name = name_of(row) if row else _(book.name)
        found.append(Laid(name, each, Layout("", name, None, True, spots), unsure, row))
    return found


def show(user, shelf, laid: Laid) -> None:
    """Gets the things themselves for the page of one book: the first in each place, or the ones elsewhere that could
    fill it, and those that may belong in it."""
    spots = laid.layout.spots
    for spot in spots:
        spot.items, spot.others = spot.items[:1], [] if spot.items else spot.others
    wanted = {held.pk for spot in spots for held in [*spot.items, *spot.others]} | {held.pk for held in laid.unsure}
    shelves = shelves_of(user, type=shelf.type_id) | {shelf.pk: shelf}
    items = Item.objects.filter(collection__in=list(shelves)).select_related("owner")
    items = items.defer("search_text", "private_text", "notes", "synced", "edited").in_bulk(wanted)
    shelve(items.values(), shelves)

    def whole(held: list[Held]) -> list[Item]:
        return [items[one.pk] for one in held if one.pk in items]

    for spot in spots:
        spot.items, spot.others = whole(spot.items), whole(spot.others)
    laid.unsure = sorted(whole(laid.unsure), key=lambda item: (item.sort_title, item.pk))


def _titled(slot: Slot) -> str:
    """What a place is called by itself: "1999-P Delaware"."""
    own = slot.title if slot.title and slot.title not in slot.label else ""
    return " ".join(filter(None, (slot.label, own, said(slot.maker) if slot.maker else "")))
