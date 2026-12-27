"""What a plugin that adds a feature, such as Decks, is made with. It imports from here and a few parts of Python, and
nothing else of HoardStuff: packages/code.py refuses it otherwise. What is listed here can't change without raising API.

A plugin is one class, a Feature. HoardStuff calls it with a Here, which stands for one person who looks at one
collection. Everything the plugin sees or changes goes through that, so it can't see what the person can't, and is told
when it does something it didn't ask for. The guide is in the marketplace's repository."""

from django import forms
from django.utils.timezone import localdate as today
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, gettext_noop, ngettext, pgettext

from hoardstuff.colors import text_on
from hoardstuff.inventory.facets import plain
from hoardstuff.inventory.wording import said

from .asking import NotAsked
from .here import Bundle, Found, Here, Row, Shelf, Thing, Told
from .recognizing import Match, Printed, Prints, Recognizer
from .shown import Away, Shown

__all__ = [
    "API", "Away", "Bundle", "Feature", "Found", "Here", "Match", "NotAsked", "Printed", "Prints", "Recognizer", "Row",
    "Shelf", "Shown", "Thing", "Told", "_", "forms", "gettext_lazy", "gettext_noop", "ngettext", "page", "pgettext",
    "plain", "said", "text_on", "today",
]  # fmt: skip

API = 1  # raised when a plugin written for the one before would stop working


class Feature:
    """One plugin. Fill in what it adds: HoardStuff shows only that. It keeps nothing in itself."""

    api = API

    # What people read about each kind of thing it keeps that holds things, by the name of the kind. HoardStuff's own
    # pages show those, such as that of a thing: `Words` in bundles/kinds.py says what each has to have.
    words: dict[str, dict] = {}
    # More ways to look at a collection, beside covers and lists: {"decks": gettext_lazy("Decks")}
    views: dict[str, str] = {}

    # What the pages with the camera say when this knows things by their picture: "photo" for the button that takes a
    # photo, and "closest" for the one that shows what something looks most like.
    camera: dict[str, str] = {}
    # What the page of data sources says about each file that it "fetches": what it is for ("about"), and what goes on
    # once it is "here" and as long as it is "not_here".
    fetched: dict[str, dict[str, str]] = {}

    def view(self, here: Here, key: str) -> Shown:
        """What one of those shows."""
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
        return ngettext("%(many)s thing", "%(many)s things", many) % {"many": many}

    def part_for(self, here: Here, bundle: Bundle, thing: Thing) -> str:
        """The part of it that a thing goes in, unless someone says otherwise."""
        return ""


def page(address: str, *, post: bool = False):
    """Makes a method of a Feature a page of its own, below that of a collection. It gets a Here, and a number for each
    <n> in the address: @page("<n>/edit/"). With *post*, it is only for forms. A page that is just opened changes
    nothing. The page "<n>/" is that of something the plugin keeps, and "new/" starts one."""

    def mark(method):
        method.page = address, post
        return method

    return mark
