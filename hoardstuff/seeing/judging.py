"""Which words fit a picture, from the numbers that a model has for both."""

import zlib
from functools import cache
from pathlib import Path

from .model import FINE, np
from .words import ALL, BROADER, KINDS, MORE, MOST, MOST_STONES, STONES

FOLDER = Path(__file__).with_name("numbers")  # a file for each model, written by scripts/make_words.py
# How much more a word has to fit than it usually fits a picture, in standard deviations. More for the words in
# more_words.py: there are so many of them that one often fits a little by chance.
SURE, SURER = 2.5, 3.2
# Of words under the same broader one only the best can be right. How sure it has to be of that, up to 1, and how
# much a small difference counts, which is how the models were taught.
APART, SHARP = 0.75, 110


class _Known:
    """What a model has for the words."""

    def __init__(self, name: str):
        with np.load(FOLDER / f"{name}.npz") as found:
            self.keys = [str(key) for key in found["keys"]]
            self.said = found["numbers"].astype(np.float32).T / FINE
            self.usual, self.spread = found["usual"], found["spread"]
        self.at = {key: at for at, key in enumerate(self.keys)}
        more = {word.key for word in MORE}
        self.sure = np.array([ALL[key].strict + (SURER if key in more else SURE) for key in self.keys], np.float32)
        self.under = {}
        for key, broader in BROADER.items():
            self.under.setdefault(broader, []).append(self.at[key])


@cache
def known(name: str) -> _Known:
    return _Known(name)


@cache
def version(name: str) -> str:
    """Changes with the words, so that pictures are judged again."""
    rules = repr((SURE, SURER, APART, SHARP, MOST, MOST_STONES, ALL, BROADER)).encode()
    return f"{zlib.crc32((FOLDER / f'{name}.npz').read_bytes() + rules):08x}"


def judge(name: str, numbers, allowed: frozenset[str]) -> list[str]:
    """The words that fit best, out of the *allowed* ones, the surest first. *name* is the model's."""
    model = known(name)
    alike = numbers @ model.said
    score = (alike - model.usual) / model.spread
    score -= score.mean()  # some pictures are a little like everything
    score -= model.sure
    for broader, group in model.under.items():
        best = group[int(np.argmax(alike[group]))]
        chance = np.exp((alike[group] - alike[best]) * SHARP)
        fits, clear = score[best], 1 / chance.sum() >= APART
        score[group] = -1
        if fits >= 0:  # it is one of these at least
            at = model.at[broader]
            score[at] = max(score[at], fits)
            if clear:
                score[best] = fits
    found = []
    for at in np.argsort(-score, kind="stable"):
        if score[at] < 0 or len(found) == MOST:
            break
        if model.keys[at] in allowed:
            found.append(model.keys[at])
    # A piece of jewelry is one thing, and mostly has few materials.
    spare = {key for group, most in ((KINDS, 1), (STONES, MOST_STONES)) for key in _of(group, found)[most:]}
    return [key for key in found if key not in spare]


def _of(group, found: list[str]) -> list[str]:
    return [key for key in found if ALL[key] in group]
