"""Which words fit a picture, and how well a phrase does, from the numbers that a model has for each."""

import zlib
from functools import cached_property

from hoardstuff.plugins.features import arrays, np

from .words import ALL, BROADER, KINDS, MORE, MOST, MOST_STONES, STONES

FINE = 32767  # the numbers of words are kept as whole ones of two bytes, this times as large
# How much more a word has to fit than it usually fits a picture, in standard deviations. More for the words in
# more_words.py: there are so many of them that one often fits a little by chance.
SURE, SURER = 2.5, 3.2
# Of words under the same broader one only the best can be right. How sure it has to be of that, up to 1, and how
# much a small difference counts, which is how the models were taught.
APART, SHARP = 0.75, 110


class Judge:
    """What one model has for the words. *data* gives a file of our folder `data`, from scripts/make_words.py."""

    def __init__(self, name: str, data):
        self.name, self.data = name, data
        raw = data(f"{name}.npz")
        found = arrays(raw)
        self.keys = [str(key) for key in found["keys"]]
        self.said = found["numbers"].astype(np.float32).T / FINE
        self.usual, self.spread = found["usual"], found["spread"]
        self.at = {key: at for at, key in enumerate(self.keys)}
        more = {word.key for word in MORE}
        self.sure = np.array([ALL[key].strict + (SURER if key in more else SURE) for key in self.keys], np.float32)
        self.under = {}
        for key, broader in BROADER.items():
            self.under.setdefault(broader, []).append(self.at[key])
        rules = repr((SURE, SURER, APART, SHARP, MOST, MOST_STONES, ALL, BROADER)).encode()
        self.version = f"{zlib.crc32(raw + rules):08x}"

    def judge(self, numbers, allowed: frozenset[str]) -> list[str]:
        """The words that fit best, out of the *allowed* ones, the surest first."""
        alike = numbers @ self.said
        score = (alike - self.usual) / self.spread
        score -= score.mean()  # some pictures are a little like everything
        score -= self.sure
        for broader, group in self.under.items():
            best = group[int(np.argmax(alike[group]))]
            chance = np.exp((alike[group] - alike[best]) * SHARP)
            fits, clear = score[best], 1 / chance.sum() >= APART
            score[group] = -1
            if fits >= 0:  # it is one of these at least
                at = self.at[broader]
                score[at] = max(score[at], fits)
                if clear:
                    score[best] = fits
        found = []
        for at in np.argsort(-score, kind="stable"):
            if score[at] < 0 or len(found) == MOST:
                break
            if self.keys[at] in allowed:
                found.append(self.keys[at])
        # A piece of jewelry is one thing, and mostly has few materials.
        spare = {key for group, most in ((KINDS, 1), (STONES, MOST_STONES)) for key in _of(group, found)[most:]}
        return [key for key in found if key not in spare]

    @cached_property
    def _phrases(self):
        """How alike a phrase and a picture are that have nothing to do with each other: see scripts/make_words.py."""
        found = arrays(self.data(f"{self.name}-usual.npz"))
        middle, half = found["middle"], found["apart"].astype(np.float32) * found["scale"]
        apart = np.zeros((len(middle), len(middle)), np.float32)
        apart[np.triu_indices(len(middle))] = half
        apart += np.triu(apart, 1).T
        # Some pictures are a little like everything, which is how well all our words fit them.
        return middle, apart, (self.said / self.spread).mean(axis=1), (self.usual / self.spread).mean()

    def fit(self, phrase, pictures):
        """How well each picture fits a phrase, from the numbers of both."""
        middle, apart, all_words, usually = self._phrases
        alike = (pictures @ phrase - middle @ phrase) / (phrase @ apart @ phrase) ** 0.5
        return alike - (pictures @ all_words - usually)


def _of(group, found: list[str]) -> list[str]:
    return [key for key in found if ALL[key] in group]
