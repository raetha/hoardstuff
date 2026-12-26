"""Searching pictures for any phrase, such as "a woman reading a book". A switch of its own, since it needs the other
half of the model: see "Searching for any phrase" in docs/architecture.md."""

import hashlib
from functools import cache as once

from django.core.cache import cache

from hoardstuff import siteconfig
from hoardstuff.inventory import things

from . import fetching, keeping
from . import on as keywords_on
from .models import Look

ASKED = ("{}", "a painting of {}", "a photo of {}", "a drawing of {}")  # and the numbers of these together
FITS, PERHAPS = 3.2, 2.3  # how much more than usual a picture has to fit, in standard deviations
MOST, FEW = 24, 6  # with fewer than a few that fit, those that perhaps do fill it up to that many
SHORTEST, LONGEST = 3, 200  # letters
KEPT_FOR = 30 * 24 * 60 * 60  # seconds that the numbers of a phrase are kept. Working them out takes a while


def on() -> bool:
    return keywords_on() and siteconfig.enabled("picture_search")


def tidy(phrase: str) -> str:
    """As the model learned to read. Empty when there is nothing to look for, such as for a barcode."""
    phrase = " ".join(phrase.lower().split())
    return phrase if SHORTEST <= len(phrase) <= LONGEST and any(letter.isalpha() for letter in phrase) else ""


def can_find(phrase: str) -> bool:
    return bool(on() and tidy(phrase) and fetching.ready(fetching.reader()))


@once
def _usual(name: str):
    """How alike a phrase and a picture are that have nothing to do with each other: see scripts/make_words.py."""
    from .judging import FOLDER, known
    from .model import np

    with np.load(FOLDER / f"{name}-usual.npz") as found:
        middle, half = found["middle"], found["apart"].astype(np.float32) * found["scale"]
    apart = np.zeros((len(middle), len(middle)), np.float32)
    apart[np.triu_indices(len(middle))] = half
    apart += np.triu(apart, 1).T
    words = known(name)
    # Some pictures are a little like everything, which is how well all our words fit them.
    return middle, apart, (words.said / words.spread).mean(axis=1), (words.usual / words.spread).mean()


def _numbers(name: str, phrase: str):
    from .model import np, unit
    from .reading import Read

    key = f"phrase:{name}:{hashlib.sha256(phrase.encode()).hexdigest()}"
    if (kept := cache.get(key)) is None:
        reads = Read(fetching.reader().file_here)
        kept = unit(np.mean([reads.read(way.format(phrase)) for way in ASKED], axis=0)).astype("<f4").tobytes()
        cache.set(key, kept, KEPT_FOR)
    return np.frombuffer(kept, "<f4")


def fit(name: str, phrase, pictures):
    """How well each picture fits, from the numbers of both."""
    middle, apart, all_words, usually = _usual(name)
    alike = (pictures @ phrase - middle @ phrase) / (phrase @ apart @ phrase) ** 0.5
    return alike - (pictures @ all_words - usually)


def find(person, phrase: str, without=()) -> tuple[list[int], list[int]]:
    """The things that this person sees whose pictures fit a phrase, and a few that perhaps do, by number and the
    best first. Leaves out those *without*."""
    from .model import FINE, np

    name = fetching.chosen().name
    seen = {thing.pk for thing in things.seen_by(person).things} - set(without)
    rows = Look.objects.filter(picture__in=keeping.telling(), model=name).values_list("picture__item_id", "numbers")
    rows = [(item, bytes(numbers)) for item, numbers in rows if item in seen and numbers]
    if not rows:
        return [], []
    pictures = np.frombuffer(b"".join(numbers for _item, numbers in rows), "<i2").reshape(len(rows), -1)
    fits = fit(name, _numbers(name, tidy(phrase)), pictures.astype(np.float32) / FINE)
    best = {}  # by the picture that fits best
    for at in np.argsort(-fits, kind="stable"):
        best.setdefault(rows[at][0], fits[at])
    sure = [item for item, fits in best.items() if fits >= FITS][:MOST]
    perhaps = [item for item, fits in best.items() if PERHAPS <= fits < FITS]
    return sure, perhaps[: max(FEW - len(sure), 0)]
