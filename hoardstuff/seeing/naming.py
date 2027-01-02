"""What a photo is of, for the scanner: a coin, a painting, a chair. Keywords say what is in a picture that a thing has
already, and this says what the thing is, before there is one."""

from threading import Lock

from PIL import Image

from hoardstuff import packages
from hoardstuff.plugins import running

from . import fetching, on, shown

SURE = 0.15  # how likely it has to be to be named, and how many are at most
MOST = 3
one_at_a_time = Lock()  # the large model wants a lot of memory


def can() -> bool:
    """Whether photos can be recognized now: an administrator turned it on, and the model is here."""
    return bool(on() and fetching.ready() and _things())


def _things() -> tuple[str, ...]:
    plugin = running.sight()
    return running.safely(plugin.key, (), plugin.feature.things)


def what_is(photo: Image.Image) -> list[str]:
    """What it most likely is, the likeliest first. Nothing when that isn't clear."""
    from hoardstuff.numbers import np

    plugin, file = running.sight(), fetching.ready()

    def look() -> dict[str, float]:
        with one_at_a_time:
            opened = fetching.opened(file)
            side = plugin.feature.side(opened)
            square = np.asarray(photo.convert("RGB").resize((side, side), Image.Resampling.BILINEAR))[None]
            return plugin.feature.name_thing(fetching.chosen().name, plugin.feature.look(opened, square)[0])

    chances = running.safely(plugin.key, {}, look)
    likely = sorted((chance, thing) for thing, chance in chances.items() if thing and chance >= SURE)
    return [thing for _chance, thing in reversed(likely)][:MOST]


def kinds_of(things: list[str]) -> list[str]:
    """The kinds of collection that these go in, as the packages of the types say, in the same order."""
    says = packages.of_each("looks_like")
    return list(dict.fromkeys(kind for thing in things for kind, names in says.items() if thing in names))


def called(things: list[str]) -> str:
    return ", ".join(shown(thing) for thing in things)
