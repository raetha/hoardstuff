"""The places in a book: which there are, from the lines that say so, and which of them a stamp goes in.

Nothing says which stamp is in which place. It is worked out when a page asks, from what each stamp says it is, so a
stamp fills its place in every book it belongs in, and leaves it when it is sold. One that fits but doesn't say enough,
such as its country, is offered instead of being guessed at."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from functools import cached_property, lru_cache

from hoardstuff.plugins.features import Bundle, plain

from .facts import LONGEST, Facts, country, number, value

MOST = 1500  # places in one book


@dataclass(frozen=True)
class Slot:
    label: str
    year: int | None = None
    title: str = ""
    number: str = ""  # in a catalogue
    beside: bool = False  # a rarity: shown after the book, and not counted

    @cached_property
    def key(self) -> str:
        """What it is known by when someone leaves it out. It is stored, so it never changes: the empty parts are from
        when stamps and coins had their books together."""
        parts = (str(self.year or ""), "", "", self.title, "", "", self.number)
        return "|".join(plain(part) if part else "" for part in parts)[:300]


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
def read(lines: str) -> tuple[Slot, ...]:
    """The places that these lines ask for, each once, as they were written."""
    found = {}
    for line in lines.splitlines():
        text = line.strip()[:LONGEST]
        beside, text = text.startswith("?"), text.removeprefix("?").strip()
        for slot in _stamps(text) if text else ():
            found.setdefault(slot.key, replace(slot, beside=beside))
        if len(found) >= MOST:
            break
    return tuple(found.values())[:MOST]


@dataclass(frozen=True)
class Design:
    """What a book has places for."""

    slots: tuple[Slot, ...]
    maker: str = ""
    face_value: str = ""

    @cached_property
    def by_year(self) -> dict[int | None, list[int]]:
        found = defaultdict(list)
        for at, slot in enumerate(self.slots):
            found[slot.year].append(at)
        return dict(found)

    @cached_property
    def one_kind(self) -> tuple[str, str]:
        """The country and face value of all of it."""
        return country(self.maker), value(self.face_value)

    def places_of(self, facts: Facts) -> tuple[list[int], bool]:
        """Where something goes, as places in `slots`, and whether it might belong here but doesn't say enough."""
        said = [*zip(self.one_kind, (facts.country, facts.value), strict=True)]
        # Most things aren't for this book at all, which is seen without looking at its places.
        if any(wanted and has and wanted != has for wanted, has in said):
            return [], False
        near = [at for year in {facts.year, None} for at in self.by_year.get(year, ())]
        near = [at for at in near if self._same(self.slots[at], facts)]
        named = [at for at in near if self._names(at, near, facts)]
        if all(has or not wanted for wanted, has in said):
            return named, False
        return [], any(self.slots[at].year and not self.slots[at].beside for at in named)

    def _same(self, slot: Slot, facts: Facts) -> bool:
        """Whether its number is right, or its name where the stamp has no number."""
        if slot.number and facts.number:
            return facts.number == number(slot.number)
        return not slot.number or bool(slot.title) and plain(slot.title) == facts.title

    def _names(self, at: int, near: list[int], facts: Facts) -> bool:
        """Whether it has this place's name, or the last word of it where no other place has that."""
        slot = self.slots[at]
        if slot.number or plain(slot.title) in facts.words:
            return True
        last = slot.title.split()[-1]
        alone = Counter(self.slots[one].title.split()[-1] for one in near if self.slots[one].title)
        return len(last) > 3 and alone[last] == 1 and plain(last) in facts.words


def design_for(book: Bundle) -> Design:
    said = book.data
    return Design(read(said.get("lines", "")), said.get("maker", ""), said.get("face_value", ""))
