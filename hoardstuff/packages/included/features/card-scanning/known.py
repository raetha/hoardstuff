"""The list of all known cards, and which of them one in front of the camera looks like.

scripts/card_pictures.py in HoardStuff's repository makes the list, which is the same for everyone, so a server only
downloads that. docs/card-scanning.md has the reasons."""

import json
from dataclasses import dataclass, field
from functools import cached_property

from hoardstuff.plugins.features import Match, Printed, Prints, Recognizer

from .prints import LONG

FORM = 2  # goes up, here and in the address of the list, when a fingerprint or the file is made in another way
# How many bits may differ for a card to be this one for sure, and to be worth showing.
SURE, ALIKE = 44, 84
SAME = 24  # and for two pictures to be of the same thing, in another printing


@dataclass
class Known(Recognizer):
    """Fingerprints, and what each is of: the plugin that knows the card, its number there, and what is on it."""

    prints: list[int] = field(default_factory=list)
    numbers: list[str] = field(default_factory=list)
    sources: list[tuple[str, int]] = field(default_factory=list)  # in the order they are in, with how many each has
    texts: list[str] = field(default_factory=list)  # each as Printed packs it, since few of them are ever read

    sure = SURE

    def pack(self) -> bytes:
        about = {"form": FORM, "sources": self.sources}
        prints = b"".join(one.to_bytes(LONG) for one in self.prints)
        rows = [
            f"{number}\t{text}"
            for number, text in zip(self.numbers, self.texts or [""] * len(self.numbers), strict=True)
        ]
        return b"".join((json.dumps(about).encode(), b"\n", prints, "\n".join(rows).encode()))

    @classmethod
    def unpack(cls, body: bytes) -> Known:
        """Raises ValueError for anything that isn't such a list."""
        first, _line, rest = body.partition(b"\n")
        about = json.loads(first)
        if not isinstance(about, dict) or about.get("form") != FORM:
            raise ValueError("made in another way")
        sources = [(str(key), int(count)) for key, count in about["sources"]]
        many = sum(count for _key, count in sources)
        if any(count < 0 for _key, count in sources) or rest.count(b"\n", many * LONG) != max(many - 1, 0):
            raise ValueError("not complete")
        rows = [row.partition("\t") for row in rest[many * LONG :].decode().split("\n")]
        prints = [int.from_bytes(rest[start : start + LONG]) for start in range(0, many * LONG, LONG)]
        return cls(prints, [row[0] for row in rows], sources, [row[2] for row in rows])

    @cached_property
    def _table(self) -> Prints:
        return Prints(b"".join(one.to_bytes(LONG) for one in self.prints))

    def source_of(self, row: int) -> str:
        for key, count in self.sources:
            if row < count:
                return key
            row -= count
        raise IndexError

    def off(self, guesses: list[bytes], source: str, numbers: set[str]) -> dict[str, int]:
        """In how many bits these cards of a source differ from the guess that is nearest to each."""
        start = 0
        for key, count in self.sources:
            if key == source:
                break
            start += count
        else:
            return {}
        rows = [row for row in range(start, start + count) if self.numbers[row] in numbers]
        found: dict[str, int] = {}
        if rows and guesses:
            near = [self._table.off(guess, rows) for guess in guesses]
            for at, row in enumerate(rows):
                nearest = min(one[at] for one in near)
                found[self.numbers[row]] = min(nearest, found.get(self.numbers[row], nearest))
        return found

    def _match(self, row: int, source: str, number: str, off: int, guess: int) -> Match:
        # A card with two sides has a row for each, one after the other.
        side = int(row > 0 and self.numbers[row - 1] == number)
        return Match(source, number, off, guess, side, self._hex(row), Printed.unpack(self.texts[row]))

    def _hex(self, row: int) -> str:
        return f"{self.prints[row]:0{2 * LONG}x}"

    def apart(self, matches: list[Match], most: int) -> list[Match]:
        """The first of them, without those that look the same as one before."""
        kept: list[Match] = []
        for match in matches:
            if len(kept) == most:
                break
            print_of = int(match.print, 16)
            if all((print_of ^ int(other.print, 16)).bit_count() > SAME for other in kept):
                kept.append(match)
        return kept

    def printed(self, source: str, numbers: set[str]) -> dict[str, tuple[Printed, str]]:
        """What is on these cards of a source, and the fingerprint of each."""
        start = 0
        for key, count in self.sources:
            if key == source:
                return {
                    self.numbers[row]: (Printed.unpack(self.texts[row]), self._hex(row))
                    for row in reversed(range(start, start + count))
                    if self.numbers[row] in numbers
                }
            start += count
        return {}

    def nearest(self, guesses: list[bytes], most: int) -> list[Match]:
        """The cards that look most like one of the guesses, each once, the most alike first."""
        near: dict[int, tuple[int, int]] = {}
        for which, guess in enumerate(guesses if self.prints else ()):
            for row, off in self._table.near(guess, ALIKE):
                if (its := (off, which)) < near.get(row, (LONG * 8, 0)):
                    near[row] = its
        found: dict[tuple[str, str], Match] = {}
        for row in sorted(near, key=near.get):
            of = self.source_of(row), self.numbers[row]
            if of not in found:
                found[of] = self._match(row, *of, *near[row])
            if len(found) == most:
                break
        return list(found.values())
