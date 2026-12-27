"""The places in a book: which there are, from the lines that say so, and which of them a coin or a stamp goes in.

Nothing says which coin is in which place. It is worked out when a page asks, from what each coin says it is, so a
coin fills its place in every book it belongs in, and leaves it when it is sold. One that fits but doesn't say
enough, such as a 1921 dollar without a name, is offered instead of being guessed at."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from functools import cached_property, lru_cache

from hoardstuff.plugins.features import Bundle, plain, today

from .facts import LONGEST, Facts, country, number, value, words
from .printed import BOOKS, CHECKED, US, Printed, by_key

MOST = 1500  # places in one book
US_MARKS = ("P", "D", "S", "W", "O", "CC")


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
        return words(self.variety).partition("|")[0]

    @cached_property
    def key(self) -> str:
        """What it is known by when someone leaves it out."""
        parts = (str(self.year or ""), self.mint, self.variety, self.title, self.face_value, self.maker, self.number)
        return "|".join(plain(part) if part else "" for part in parts)[:300]


def _coins(line: str, us: bool, marked_from: int | None, this_year: int) -> list[Slot]:
    head, title, face_value, maker = [part.strip() for part in [*line.split("|"), "", "", ""][:4]]
    dated = re.match(r"(\d{3,4})(?:\s?[-–]\s?(\d{4}\b|today\b))?", head, re.IGNORECASE)
    if not dated:
        return [Slot(title or head, title=title or head, face_value=face_value, maker=maker)]
    first, last, rest = int(dated[1]), dated[2] or dated[1], head[dated.end() :]
    last = this_year if last.casefold() == "today" else int(last)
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
def _read(
    lines: str, stamps: bool, us: bool, marked_from: int | None, checked: int, this_year: int
) -> tuple[Slot, ...]:
    found = {}
    for line in lines.splitlines():
        text = line.strip()[:LONGEST]
        beside, text = text.startswith("?"), text.removeprefix("?").strip()
        if text:
            # Several years in one line, as in "1980 S, 1981 S", are a place each.
            parts = [text] if stamps or "|" in text else re.split(r"\s*[,;]\s*(?=\d{4}\b)", text)
            asked = _stamps(text) if stamps else [s for part in parts for s in _coins(part, us, marked_from, this_year)]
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
    printed.py."""
    return _read(lines, stamps, us, marked_from, checked, today().year)


@dataclass(frozen=True)
class Design:
    """What a book has places for, whoever's it is."""

    slots: tuple[Slot, ...]
    maker: str = ""
    face_value: str = ""
    coin: str = ""  # what a new one is called
    known_by: tuple[str, ...] = ()
    printed: Printed | None = None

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
        for other in BOOKS if self.printed and self.face_value else ():
            if other != self.printed and (other.maker, value(other.face_value)) == (self.maker, value(self.face_value)):
                for slot in design_of(other).slots:
                    found[slot.year] |= {words(name) for name in (*other.known_by, slot.title) if name}
        mine = {words(name) for name in self.known_by}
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
        mine = any(words(name) in facts.words for name in self.known_by)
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
                return (sure or None) if facts.number == number(slot.number) else False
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
        said = facts.words.replace("washingtonquarter", "quarter")
        bare = re.sub(r" (nickel|dime|quarter|half dollar)$", "", slot.title)
        if words(slot.title) in said or words(bare) in said:
            return True
        last = slot.title.split()[-1]
        alone = Counter(self.slots[one].title.split()[-1] for one in near if self.slots[one].title)
        titles = {self.slots[one].title for one in near if self.slots[one].title.split()[-1:] == [last]}
        return len(last) > 3 and bool(alone[last]) and len(titles) == 1 and words(last) in said


def design_of(printed: Printed) -> Design:
    return _design_of(printed, today().year)


@lru_cache(maxsize=100)
def _design_of(printed: Printed, this_year: int) -> Design:
    us = printed.maker == US
    slots = read(printed.lines, us=us, marked_from=printed.marked_from, checked=CHECKED)
    return Design(slots, printed.maker, printed.face_value, printed.coin, printed.known_by, printed)


def design_for(book: Bundle, stamps: bool) -> Design:
    """What is in a book that someone has."""
    said = book.data
    if printed := by_key().get(said.get("printed")):
        return design_of(printed)
    maker = said.get("maker", "")
    slots = read(said.get("lines", ""), stamps=stamps, us=country(maker) == "us")
    return Design(slots, maker, said.get("face_value", ""), book.name)
