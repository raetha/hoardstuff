"""What a plugin that knows things by their picture is made with, such as Card scanning. The phone makes a fingerprint
of what the camera sees, with a script of the plugin, and the plugin says here which things have one like it."""

import re
from dataclasses import dataclass

from hoardstuff.lookup.printed import Printed

MOST_GUESSES = 40
LONG = 32  # bytes of a fingerprint


@dataclass(frozen=True)
class Match:
    """Something that looks like what the camera sees."""

    source: str  # the plugin that details of it come from, and what it is there
    source_id: str
    off: int  # how many bits differ. None at all means that the phone laid it beside its picture, and it fits
    guess: int  # and from which of the guesses
    side: int  # 1 for the back of something with two sides
    print: str  # its own fingerprint, in letters
    printed: Printed


class Prints:
    """Many fingerprints, one after the other, which are quick to compare with one."""

    def __init__(self, body: bytes):
        from hoardstuff.numbers import np  # only a server that uses this needs the memory it takes

        self._table = np.frombuffer(body, np.uint64).reshape(-1, LONG // 8)

    def _off(self, one: bytes, rows=slice(None)):
        from hoardstuff.numbers import np

        return np.bitwise_count(self._table[rows] ^ np.frombuffer(one, np.uint64)).sum(axis=1, dtype=np.int64)

    def off(self, one: bytes, rows: list[int]) -> list[int]:
        """In how many bits each of these rows differs from it."""
        return self._off(one, rows).tolist()

    def near(self, one: bytes, most: int) -> list[tuple[int, int]]:
        """The rows that differ from it in at most so many bits, each with how many."""
        off = self._off(one)
        rows = (off <= most).nonzero()[0]
        return list(zip(rows.tolist(), off[rows].tolist(), strict=True))


class Recognizer:
    """What a plugin makes of the list it fetches, in Feature.read(). Fill in all of it."""

    sure = 0  # how many bits may differ for it to be this one

    def nearest(self, guesses: list[bytes], most: int) -> list[Match]:
        """What looks most like one of these guesses at where it is, each once, the most alike first."""
        raise NotImplementedError

    def apart(self, matches: list[Match], most: int) -> list[Match]:
        """The first of them, without those that look the same as one before."""
        raise NotImplementedError

    def off(self, guesses: list[bytes], source: str, numbers: set[str]) -> dict[str, int]:
        """In how many bits these things of a source differ from the guess that is nearest to each."""
        raise NotImplementedError

    def printed(self, source: str, numbers: set[str]) -> dict[str, tuple[Printed, str]]:
        """What is printed on these things of a source, and the fingerprint of each."""
        raise NotImplementedError


def parse(text: str) -> list[bytes]:
    """The fingerprints in an address: guesses at where the edges of one thing are. Empty when they aren't any."""
    if len(text) > MOST_GUESSES * (2 * LONG + 1) or not re.fullmatch(
        rf"[0-9a-f]{{{2 * LONG}}}(\.[0-9a-f]{{{2 * LONG}}})*", text
    ):
        return []
    return [bytes.fromhex(one) for one in text.split(".")]
