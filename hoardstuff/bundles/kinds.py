"""What kinds of bundles there are, and what each may say of itself. A row goes by the names of its plugin and its kind,
so neither is ever renamed."""

from collections.abc import Callable
from dataclasses import dataclass, field

MOST_TEXT = 100_000  # letters, for a rule that says no less


@dataclass(frozen=True)
class Kind:
    plugin: str
    key: str
    feature: str  # the feature of a type that it is for: inventory/features.py
    # What its data can have: {"text": 300}, or {"words": 50, "each": 300} for a list of texts.
    keeps: dict[str, dict] = field(hash=False)
    parts: tuple[str, ...] = ("",)  # that a thing can be in. The first is where it goes without one
    owned: bool = False  # whether it is of one person, who can change it. Or else of whoever manages the collection
    holds: bool = False  # whether the things in it are really there, and not in their place
    most: int = 200  # in one collection
    # Goes over the data once more. None when it makes no sense at all.
    check: Callable[[dict], dict | None] = field(default=lambda data: data, hash=False)
    called: Callable = field(default=lambda bundle: bundle.name, hash=False)  # its name for whoever looks

    def fits(self, shelf) -> bool:
        return bool(getattr(shelf.type.has, self.feature)) and not (self.holds and shelf.public)

    def clean(self, data) -> dict | None:
        """What of this may be kept. It can come from a form, or from a file that someone altered."""
        found = {}
        for name, rule in self.keeps.items() if isinstance(data, dict) else ():
            value = data.get(name)
            if "words" in rule and isinstance(value, list):
                value = [word[: rule["each"]] for word in value if isinstance(word, str)][: rule["words"]]
            elif "words" in rule or not isinstance(value, str):
                continue
            else:
                value = value.strip()[: rule.get("text", MOST_TEXT)].strip()
            if value:
                found[name] = value
        return self.check(found)


def _deck(data: dict) -> dict:
    from hoardstuff import card_games

    game = card_games.of(data.get("game", ""))
    if data.get("format") not in {card_games.CUSTOM, *game.deck_types}:
        data.pop("format", None)
    if data.get("format") != card_games.CUSTOM:
        data.pop("format_name", None)
    said = data.pop("colors", ())
    colors = [color for color in game.colors if color in said]
    return data | ({"colors": colors} if colors else {})


def _book(data: dict) -> dict | None:
    from hoardstuff.inventory.printed_books import by_key

    if "printed" in data:
        data.pop("lines", None)
        return data if data["printed"] in by_key() else None
    return data if data.get("lines") else None


def _book_name(book) -> str:
    from hoardstuff.inventory.slots import name_of

    return name_of(book)


DECK = Kind(
    "decks", "deck", "decks",
    {
        "game": {"text": 300},  # as the maker of its cards says it
        "format": {"text": 20},  # its type: a key in its game's deck_types, or CUSTOM
        "format_name": {"text": 60},  # what someone calls a custom one
        "style": {"text": 60},  # such as Aggro
        "colors": {"words": 20, "each": 60},  # what someone said. Nothing for what its cards say
        "note": {"text": 2000},
    },
    parts=("main", "commander", "extra", "side"), owned=True, holds=True, check=_deck,
)  # fmt: skip
BOOK = Kind(
    "coin-books", "book", "places",
    {
        "printed": {"text": 40},  # the key of one from printed_books.py. The rest says it here
        "maker": {"text": 300},  # the country
        "face_value": {"text": 60},
        "lines": {"text": 20_000},  # what has a place in it, as someone wrote it
        "left_out": {"words": 1500, "each": 300},  # the keys of places that nobody here wants to fill
    },
    check=_book, called=_book_name,
)  # fmt: skip
KINDS = (DECK, BOOK)
NONE = Kind("", "", "", {})


def named(plugin: str, key: str) -> Kind | None:
    return next((kind for kind in KINDS if (kind.plugin, kind.key) == (plugin, key)), None)


def of(bundle) -> Kind:
    """The kind of a bundle, also of one whose plugin isn't there."""
    return named(bundle.plugin, bundle.kind) or NONE
