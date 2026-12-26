"""Knows a card by what it looks like.

A fingerprint is 256 bits that say how light and colour go up and down over a card, coarsely. Two pictures of one
card differ in a few of them, and those of two cards in many. The phone makes the fingerprint (static/cards.js), so
the picture never comes here. scripts/card_pictures.py makes the list of those of all known cards, which is the same
for everyone, so each server only downloads that. docs/architecture.md, "Cards by their picture", has the reasons."""

import gzip
import json
import logging
import math
import os
import re
import tempfile
import threading
import zlib
from dataclasses import astuple, dataclass, field
from datetime import timedelta
from functools import cache, cached_property
from pathlib import Path

from django.conf import settings
from django.utils import timezone

from hoardstuff import needs

from .http import SourceError, body_of, getting, reaching, user_agent

log = logging.getLogger(__name__)

ADDRESS = "https://github.com/raetha/hoardstuff/releases/download/card-pictures/cards-2.gz"
FORM = 2  # goes up, here and in ADDRESS, when a fingerprint or the file is made in another way
MOST, UNPACKED = 40 * 1024 * 1024, 100 * 1024 * 1024
FRESH = timedelta(days=7)

SIDE = 32
BITS = (128, 64, 64)  # of the light and of the two colours
LONG = sum(BITS) // 8
# How many bits may differ for a card to be this one for sure, and to be worth showing.
SURE, ALIKE = 44, 84
SAME = 24  # and for two pictures to be of the same thing, in another printing


# ---- making one


@cache
def _waves() -> tuple[list[tuple[int, int]], list[list[float]]]:
    coarsest = sorted((3 * down + 4 * across, down, across) for down in range(SIDE) for across in range(SIDE))
    waves = [[math.cos(math.pi * (2 * i + 1) * wave / (2 * SIDE)) for i in range(SIDE)] for wave in range(SIDE)]
    return [(down, across) for _far, down, across in coarsest[1:]], waves


def fingerprint(picture) -> bytes:
    """Of a picture (PIL) that shows a whole card and nothing else."""
    from PIL import Image

    small = picture.convert("RGB").resize((SIDE, SIDE), Image.Resampling.BOX)
    light, blue, red = [], [], []
    for r, g, b in small.get_flattened_data():
        grey = 0.299 * r + 0.587 * g + 0.114 * b
        light.append(grey)
        blue.append(b - grey)
        red.append(r - grey)
    coarsest, waves = _waves()
    bits = 0
    for grid, count in zip((light, blue, red), BITS, strict=True):
        rows = [grid[start : start + SIDE] for start in range(0, SIDE * SIDE, SIDE)]
        across = {
            wave: [math.sumprod(row, waves[wave]) for row in rows] for wave in {pair[1] for pair in coarsest[:count]}
        }
        for down, wave in coarsest[:count]:
            bits = bits << 1 | (math.sumprod(across[wave], waves[down]) > 0)
    return bits.to_bytes(LONG)


MOST_GUESSES = 40


def parse(text: str) -> list[bytes]:
    """The fingerprints in an address: guesses at where the edges of one card are. Empty when they aren't any."""
    if len(text) > MOST_GUESSES * (2 * LONG + 1) or not re.fullmatch(
        rf"[0-9a-f]{{{2 * LONG}}}(\.[0-9a-f]{{{2 * LONG}}})*", text
    ):
        return []
    return [bytes.fromhex(one) for one in text.split(".")]


# ---- the list of all cards


@dataclass(frozen=True)
class Printed:
    """What is printed on a card, as far as its source says. Empty for what it doesn't."""

    name: str = ""  # with the other one it has on this printing, if any, after a |
    set_code: str = ""
    number: str = ""
    year: str = ""
    picture: str = ""  # the start of its address, where that can't be told from the card's number at the source

    def pack(self) -> str:
        return "\t".join(" ".join(one.split()) for one in astuple(self)).rstrip("\t")

    @classmethod
    def unpack(cls, text: str) -> Printed:
        return cls(*text.split("\t")[:5])


@dataclass(frozen=True)
class Listed:
    """One side of a card, as its source lists it for scripts/card_pictures.py."""

    source_id: str
    picture: str  # the address of a small one
    printed: Printed


@dataclass
class Known:
    """Fingerprints, and what each is of: the plugin that knows the card, its number there, and what is on it."""

    prints: list[int] = field(default_factory=list)
    numbers: list[str] = field(default_factory=list)
    sources: list[tuple[str, int]] = field(default_factory=list)  # in the order they are in, with how many each has
    texts: list[str] = field(default_factory=list)  # each as Printed packs it, since few of them are ever read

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
        if not isinstance(about, dict) or about.get("form") not in (1, FORM):
            raise ValueError("made in another way")
        sources = [(str(key), int(count)) for key, count in about["sources"]]
        many = sum(count for _key, count in sources)
        if any(count < 0 for _key, count in sources) or rest.count(b"\n", many * LONG) != max(many - 1, 0):
            raise ValueError("not complete")
        # The first form had no texts. A server that has such a list still knows the pictures until it gets the next.
        rows = [row.partition("\t") for row in rest[many * LONG :].decode().split("\n")]
        prints = [int.from_bytes(rest[start : start + LONG]) for start in range(0, many * LONG, LONG)]
        return cls(prints, [row[0] for row in rows], sources, [row[2] for row in rows])

    @cached_property
    def _table(self):
        import numpy as np

        return np.frombuffer(b"".join(one.to_bytes(LONG) for one in self.prints), np.uint64).reshape(-1, LONG // 8)

    def _off(self, guess: bytes, rows=slice(None)):
        """In how many bits each row differs from it."""
        import numpy as np

        return np.bitwise_count(self._table[rows] ^ np.frombuffer(guess, np.uint64)).sum(axis=1, dtype=np.int64)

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
            near = [self._off(guess, rows) for guess in guesses]
            for at, row in enumerate(rows):
                nearest = min(int(one[at]) for one in near)
                found[self.numbers[row]] = min(nearest, found.get(self.numbers[row], nearest))
        return found

    def apart(self, matches: list[Match], most: int) -> list[Match]:
        """The first of them, without those that look the same as one before."""
        kept: list[Match] = []
        for match in matches:
            if len(kept) == most:
                break
            if all((self.prints[match.row] ^ self.prints[other.row]).bit_count() > SAME for other in kept):
                kept.append(match)
        return kept

    def side(self, row: int) -> int:
        """Which side of its card a row is about: 0, or 1 when the row before is of the same one."""
        return int(row > 0 and self.numbers[row - 1] == self.numbers[row])

    def printed(self, source: str, numbers: set[str]) -> dict[str, tuple[Printed, str]]:
        """What is on these cards of a source, and the fingerprint of each."""
        start = 0
        for key, count in self.sources:
            if key == source:
                return {
                    self.numbers[row]: (Printed.unpack(self.texts[row]), f"{self.prints[row]:0{2 * LONG}x}")
                    for row in reversed(range(start, start + count))
                    if self.numbers[row] in numbers
                }
            start += count
        return {}

    def nearest(self, guesses: list[bytes], most: int) -> list[Match]:
        """The cards that look most like one of the guesses, each once, the most alike first."""
        import numpy as np

        near: dict[int, tuple[int, int]] = {}
        for which, guess in enumerate(guesses if self.prints else ()):
            off = self._off(guess)
            for row in np.flatnonzero(off <= ALIKE).tolist():
                if (its := (int(off[row]), which)) < near.get(row, (LONG * 8, 0)):
                    near[row] = its
        found: dict[tuple[str, str], Match] = {}
        for row in sorted(near, key=near.get):
            match = Match(self.source_of(row), self.numbers[row], *near[row], row)
            found.setdefault((match.source, match.source_id), match)
            if len(found) == most:
                break
        return list(found.values())


@dataclass(frozen=True)
class Match:
    source: str
    source_id: str
    off: int  # how many bits differ
    guess: int = 0  # and from which of the guesses
    row: int = 0  # where in the list it is


_loaded: tuple[int, Known] | None = None
_loading = threading.Lock()


def path() -> Path:
    return settings.DATA_DIR / "card-pictures"


def known() -> Known | None:
    """The list, or None when it isn't here yet. It takes some 90 MB, so only once someone scans a card."""
    global _loaded
    with _loading:
        try:
            made = path().stat().st_mtime_ns
            if not _loaded or _loaded[0] != made:
                _loaded = made, Known.unpack(path().read_bytes())
        except FileNotFoundError:
            _loaded = None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("the list of card pictures can't be read: %s", type(exc).__name__)
            _loaded = None
        return _loaded[1] if _loaded else None


def needed() -> needs.Needs:
    """What it takes to have the list, by how large it is now."""
    return needs.cards(needs.size_of(ADDRESS) or needs.CARDS)


def fetch() -> None:
    """Gets the list anew. Raises SourceError when that doesn't work, and leaves the old one."""
    name = "GitHub"
    with reaching(name), getting(ADDRESS, {"User-Agent": user_agent()}, (5, 30)) as answer:
        if answer.status_code != 200:
            raise SourceError(f"{name} answered {answer.status_code}", answer.status_code)
        packed = body_of(answer, MOST, within=600)
    if not needs.cards(len(packed)).fits():
        raise SourceError("there isn't enough room on the disk for it")
    try:
        opener = zlib.decompressobj(wbits=31)
        body = opener.decompress(packed, UNPACKED)
        if not opener.eof:
            raise ValueError("cut off or too long")
        Known.unpack(body)
    except (zlib.error, ValueError, KeyError, TypeError) as exc:
        raise SourceError(f"{name} sent a list that can't be read") from exc
    # Whole or not at all, since another process may be reading it.
    with tempfile.NamedTemporaryFile(dir=path().parent, prefix="card-pictures-", delete=False) as part:
        part.write(body)
    try:
        os.replace(part.name, path())
    except OSError:
        os.unlink(part.name)
        raise


def packed(known: Known) -> bytes:
    """The file that ADDRESS has."""
    return gzip.compress(known.pack(), mtime=0)


def due() -> bool:
    """Whether it is time to fetch it."""
    try:
        made = path().stat().st_mtime
    except FileNotFoundError:
        return True
    if timezone.now().timestamp() - made > FRESH.total_seconds():
        return True
    # One in an older form knows less.
    with path().open("rb") as listed:
        return f'"form": {FORM},'.encode() not in listed.readline(1000)
