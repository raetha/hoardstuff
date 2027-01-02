"""What a plugin that adds a feature, such as Decks, is made with. It imports from here and a few parts of Python, and
nothing else of HoardStuff: packages/code.py refuses it otherwise. What is listed here can't change without raising API.

A plugin is one class, a Feature. HoardStuff calls it with a Here, which stands for one person who looks at one
collection. Everything the plugin sees or changes goes through that, so it can't see what the person can't, and is told
when it does something it didn't ask for. For its parts on HoardStuff's own pages it gets an Around, which stands for
that person and all the collections they can see, and for its jobs a Work, which stands for nobody. The guide is in the
marketplace's repository."""

import io
from pathlib import Path

from django import forms
from django.utils import translation
from django.utils.timezone import localdate as today
from django.utils.translation import gettext_noop

from hoardstuff.colors import text_on
from hoardstuff.inventory.facets import plain
from hoardstuff.inventory.wording import said
from hoardstuff.lookup.http import SourceError

from . import speaking
from .around import Around, names_in
from .asking import NotAsked
from .here import Bundle, Found, Here, Row, Shelf, Thing, Told
from .recognizing import Match, Printed, Prints, Recognizer
from .shown import Away, Shown
from .working import Work

__all__ = [
    "API", "Around", "Away", "Bundle", "Feature", "Found", "Here", "Match", "NotAsked", "Printed", "Prints",
    "Recognizer", "Row", "Shelf", "Shown", "Sight", "SourceError", "Thing", "Told", "Work", "arrays", "forms",
    "gettext_noop", "names_in", "page", "plain", "said", "text_on", "today",
    "_", "gettext_lazy", "ngettext", "np", "pgettext", "pgettext_lazy",  # noqa: F822  from __getattr__
]  # fmt: skip

API = 1  # raised when a plugin written for the one before would stop working


def __getattr__(name: str):
    if name in speaking.MARKS:
        return speaking.mark(name)  # of the plugin that imports it
    if name != "np":
        raise AttributeError(name)
    from hoardstuff.numbers import np  # only for a plugin that asks for it, since it takes memory

    return np


def arrays(body: bytes) -> dict:
    """The numbers in a .npz file, by name."""
    from hoardstuff.numbers import np

    with np.load(io.BytesIO(body), allow_pickle=False) as found:
        return dict(found)


class Feature:
    """One plugin. Fill in what it adds: HoardStuff shows only that. It keeps nothing in itself."""

    api = API
    _folder = Path()  # where it is, which HoardStuff fills in

    # What people read about each kind of thing it keeps that holds things, by the name of the kind. HoardStuff's own
    # pages show those, such as that of a thing: `Words` in bundles/kinds.py says what each has to have.
    words: dict[str, dict] = {}
    # More ways to look at a collection, beside covers and lists: {"decks": gettext_lazy("Decks")}
    views: dict[str, str] = {}

    # Its part of the home page: what it is called, and what is in it, in a few words. Both are lazy.
    home: tuple[str, str] | None = None

    # What the pages with the camera say when this knows things by their picture: "photo" for the button that takes a
    # photo, and "closest" for the one that shows what something looks most like.
    camera: dict[str, str] = {}
    # What the page of services says about each file that it "fetches": what it is for ("about"), and what goes on
    # once it is "here" and as long as it is "not_here".
    fetched: dict[str, dict[str, str]] = {}

    def data(self, name: str) -> bytes:
        """What is in a file of the plugin's folder `data`."""
        return (self._folder / "data" / Path(name).name).read_bytes()

    def view(self, here: Here, key: str) -> Shown:
        """What one of those shows."""
        raise NotImplementedError

    def on_things(self, around: Around, things: list[Thing]) -> dict[int, Shown]:
        """What to add to the pages of these things, by the number of each. Leave out those with nothing to say. Each
        can have a `title`, which is the heading above it, and `data` with the same for other programs. Ask for what
        all of them need at once: there can be a hundred. For this, the plugin.json “shows” “things”."""
        raise NotImplementedError

    def on_home(self, around: Around) -> Shown | None:
        """Its part of the home page, or None when there is nothing to show now. It has to be quick. For this, the
        plugin.json “shows” “home”."""
        raise NotImplementedError

    def begin(self, here: Here) -> dict[str, str]:
        """What someone can begin with in a collection that is still empty: {address: "Start with a coin book"}."""
        return {}

    def read(self, name: str, body: bytes):
        """What it makes of a file that it "fetches", which HoardStuff keeps in memory. For the camera that is a
        Recognizer. Raises ValueError for a file that isn't right, and the last one then stays."""
        raise NotImplementedError

    def takes(self, kind: str, data: dict, about) -> dict | None:
        """Goes over what is about to be kept, which can come from a file that someone altered. Gives it as it should
        be, or None when it makes no sense. *about* gives what a package says about its own kind of thing: see
        Shelf.about."""
        return data

    def called(self, kind: str, name: str, data: dict) -> str:
        """The name of something it keeps, for whoever looks."""
        return name

    def size(self, here: Here, bundle: Bundle, rows: list[Row]) -> str:
        """How much is in something it keeps, such as "94 of 100 cards"."""
        many = sum(row.count for row in rows)
        return translation.ngettext("%(many)s thing", "%(many)s things", many) % {"many": many}

    def part_for(self, here: Here, bundle: Bundle, thing: Thing) -> str:
        """The part of it that a thing goes in, unless someone says otherwise."""
        return ""


class Sight(Feature):
    """A plugin that recognizes what is in the pictures of things. It has the model and the words. HoardStuff gets the
    model, goes through the pictures and keeps what comes out: see hoardstuff/seeing/.

    Fill in all of it. What is said here about a file is its content as an array of whole numbers up to 255, which is
    only read from the disk as far as it is used. *name* is that of a model in the plugin.json."""

    def convert(self, source, out, reads: bool, pieces: bytes | None) -> None:
        """Writes to *out* what this needs of a downloaded *source*, the half that *reads* or the one that looks. Raises
        ValueError when it isn't what it should be."""
        raise NotImplementedError

    def side(self, file) -> int:
        """How many pixels high and wide the model wants a picture."""
        raise NotImplementedError

    def look(self, file, pictures):
        """A row of numbers for each picture, with 1 as its length. *pictures* has their colours: which one, down,
        across, and red, green and blue."""
        raise NotImplementedError

    def read(self, file, phrase: str):
        """The numbers of a phrase, which lie close to those of a picture that fits it."""
        raise NotImplementedError

    def fit(self, name: str, phrase, pictures):
        """How much better than usual each picture fits a phrase, in standard deviations, from the numbers of both."""
        raise NotImplementedError

    def judge(self, name: str, numbers, words: frozenset[str]) -> list[str]:
        """Which of these words fit a picture, the surest first, from its numbers."""
        raise NotImplementedError

    def version(self, name: str) -> str:
        """Up to 8 letters that change with the words, so that every picture is judged again."""
        raise NotImplementedError

    def words(self, groups: tuple[str, ...] | None = None) -> frozenset[str]:
        """The words in these groups, as the package of a type names them, or every word there is."""
        raise NotImplementedError

    def things(self) -> tuple[str, ...]:
        """What it can say that a photo is *of*, such as a coin or a chair. Packages of types name these."""
        return ()

    def name_thing(self, name: str, numbers) -> dict[str, float]:
        """How likely a photo is of each of its things, from its numbers. "" stands for none of them."""
        return {}

    def shown(self, word: str) -> str:
        """A word or a thing in the language of whoever is looking."""
        return word

    def found_by(self, query: str) -> list[str]:
        """The words that someone may mean by a word they search for."""
        return [word for word in self.words() if word.casefold() == query.casefold()]


def page(address: str, *, post: bool = False):
    """Makes a method of a Feature a page of its own, below that of a collection. It gets a Here, and a number for each
    <n> in the address: @page("<n>/edit/"). With *post*, it is only for forms. A page that is just opened changes
    nothing. The page "<n>/" is that of something the plugin keeps, and "new/" starts one."""

    def mark(method):
        method.page = address, post
        return method

    return mark
