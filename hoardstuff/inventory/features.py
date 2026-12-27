"""What HoardStuff can do for a type of collection, by name. Pages and jobs ask for a feature, such as
`shelf.type.has.decks`, and never which type something is. A type's package says which it has, so that another type can
have the same. Some follow from its shape.

This needs nothing but Python, since it is also what a package is checked with (packages/checking.py)."""

from dataclasses import dataclass, field, replace
from functools import cache

PLAIN_SEARCH = {"title": "title", "maker": "maker"}


@dataclass(frozen=True)
class Features:
    # ---- from the shape
    flat: bool = False  # has no spine, so it stands with its front to the room
    in_piles: bool = False  # people often add several of one at once
    by_year: bool = False  # the year can be picked above a collection
    sorted_by: str = "title"  # until someone picks another order: SORTS in shelf_views.py

    # ---- from what it is
    progress: str = ""  # which words people use for how far they are: WORDS in tracking/models.py
    page_count: bool = False  # they can also say at which page, or how long they listened
    decks: bool = False
    places: str = ""  # "coins" or "stamps", when books with a place for each can be made: slots.py
    recognized: bool = False  # the camera knows it by its picture
    one_card: bool = False  # the copies of one are shown as one tile, each with photos of its own: copies.py
    framed: bool = False  # a photo can be cut to the image and to its frame: artwork.py
    machine: bool = False  # it is played on something, whose mark it shows: machines.py
    issues: bool = False  # it can be one issue of many, with a second small barcode for which one
    isbn: bool = False
    barcodes: bool = False  # its sources know which one a barcode is, so no shop has to be asked
    set_number: bool = False  # it has a number that says it all, in the detail of that name
    editions: str = ""  # what they are called: "printings", "covers", or nothing for editions
    has_sets: bool = False  # it comes in sets, not in a series. Only for our own types
    quiet: bool = False  # what is missing only shows to someone who goes and looks: series.py
    by_maker: str = ""  # what a maker is called on the page What's missing, if that goes by maker
    in_parts: bool = False  # what one maker made is divided, such as a theme into subthemes
    uncounted: str = ""  # why some of what a source lists doesn't count: series_views.py
    few_additions: bool = False  # what goes with one is seldom much, so what is missing of it is shown at once
    named_by_title: str = "always"  # whether a title tells which one it is: "always", "titled" or "never"
    in_shops: bool = True  # more than one was made, so a shop may have it under its name
    seasons: bool = False  # it can be a season of a series
    one_maker: bool = False  # people name who made it with it, and what is in a box is by whoever the box is by
    charts: str = ""  # charts of its own on the statistics page
    # What a search for a missing one is filled in with: a field of the search, and where that comes from: missing.py
    found_by: dict = field(default_factory=lambda: PLAIN_SEARCH, hash=False)
    numbered: str = ""  # what goes behind its title where only its number makes clear which it is

    @property
    def missing_by(self) -> str | None:
        """What the page What's missing goes by: "maker", or nothing for series. None when there is no such page."""
        return "maker" if self.by_maker else "" if self.quiet else None


SHAPES = {
    "card": {"flat": True, "in_piles": True, "sorted_by": "series"},
    "coin": {"flat": True, "in_piles": True, "by_year": True, "sorted_by": "year"},
    "stamp": {"flat": True, "in_piles": True, "by_year": True, "sorted_by": "year"},
    "object": {"flat": True},
}


@cache
def _packaged() -> dict[str, dict]:
    """What each package says it has, by what its things are looked up as. A type that someone made to be looked up
    the same way has it too."""
    from hoardstuff.packages import COLLECTIONS

    return {package.lookup: package.spec.get("features", {}) for package in COLLECTIONS}


@cache
def of(lookup: str, shape: str) -> Features:
    return replace(Features(), **SHAPES.get(shape, {}), **_packaged().get(lookup, {}))


def looked_up_as(name: str) -> set[str]:
    """Every `lookup` whose types have a feature, for asking the database."""
    return {lookup for lookup in _packaged() if getattr(of(lookup, ""), name)}
