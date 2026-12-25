"""Which words fit a picture, from the numbers that the model has for both."""

import zlib
from functools import cache
from pathlib import Path

from .model import FINE, np
from .words import ALL, KINDS, MOST, MOST_STONES, STONES

FILE = Path(__file__).with_name("words.npz")  # written by scripts/make_words.py
# How much more a word has to fit than it usually fits a picture, in standard deviations, and how well at all.
SURE, LEAST = 2.5, 0.077


@cache
def _known():
    with np.load(FILE) as found:
        keys = [str(key) for key in found["keys"]]
        strict = np.array([ALL[key].strict for key in keys], np.float32)
        return keys, found["numbers"].astype(np.float32).T / FINE, found["usual"], found["spread"], strict + SURE


@cache
def version() -> str:
    """Changes with the words, so that pictures are judged again."""
    return f"{zlib.crc32(FILE.read_bytes() + repr((SURE, LEAST, MOST, MOST_STONES, ALL)).encode()):08x}"


def judge(numbers, allowed: frozenset[str]) -> list[str]:
    """The words that fit best, out of the *allowed* ones, the surest first."""
    keys, said, usual, spread, sure = _known()
    alike = numbers @ said
    score = (alike - usual) / spread
    score -= score.mean()  # some pictures are a little like everything
    found = []
    for at in np.argsort(sure - score):
        if score[at] < sure[at] or len(found) == MOST:
            break
        if alike[at] >= LEAST and keys[at] in allowed:
            found.append(keys[at])
    # A piece of jewelry is one thing, and mostly has few materials.
    spare = {key for group, most in ((KINDS, 1), (STONES, MOST_STONES)) for key in _of(group, found)[most:]}
    return [key for key in found if key not in spare]


def _of(group, found: list[str]) -> list[str]:
    return [key for key in found if ALL[key] in group]
