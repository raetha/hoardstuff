"""What there is to know about decks of a card game. The package of the game says it, in its part for this plugin."""

import re

from hoardstuff.plugins.features import _, ngettext, said

CUSTOM = "custom"  # a type of deck that someone made up, with a name of its own
COMMANDER, MAIN, EXTRA, SIDE = "commander", "main", "extra", "side"  # the parts of a deck, as they are stored


class Game:
    def __init__(self, name: str, about: dict):
        self.name = about.get("name", name)  # as the maker of its cards says it
        # By the key that decks store: never rename one. Its size is how many cards such a deck has as a rule, with its
        # commander and without what is beside it.
        self.types = about.get("types", {})
        self.parts = about.get("parts", [MAIN, SIDE])
        # The kinds of cards. The first whose word is in what a card says it is, decides.
        self.kinds = about.get("kinds", [])
        self.last = about.get("last", "")  # the word of the kind that players list after all others
        self.extra = about.get("extra", [])  # words for a card that goes in the extra deck
        self.styles = about.get("styles", [])  # to suggest
        self.colors = about.get("colors", {})  # in the order players say them, each with the paint of a dot
        self.colorless = about.get("colorless", "")  # which of them stands for none

    def type_name(self, key: str, own: str = "") -> str:
        """What a type of deck is called. *own* is what someone calls a custom one."""
        if key == CUSTOM:
            return own or _("Custom")
        return said(self.types[key]["name"]) if key in self.types else ""

    def count(self, key: str, total: int) -> str:
        """How many cards are in a deck, such as "94 of 100 cards" for a type that takes that many."""
        type_ = self.types.get(key, {})
        if (size := type_.get("size")) and (type_.get("exactly") or total < size):
            return _("%(total)s of %(size)s cards") % {"total": total, "size": size}
        return cards(total)

    def part_for(self, says: str) -> str:
        """The part of a deck that a card goes in unless someone says otherwise."""
        return EXTRA if set(self.extra) & set(re.findall(r"\w+", says[:300].casefold())) else MAIN

    def kind_of(self, says: str) -> int:
        """Its place in `kinds`, or one past the end. Only the first side of a card counts, and what is before a dash:
        after that come creature types and the like."""
        says = says[:200].partition("//")[0].casefold().replace("é", "e")
        words = set(re.findall(r"[a-z]+", re.split("[—–]", says)[0]))
        return next((at for at, kind in enumerate(self.kinds) if kind["word"] in words), len(self.kinds))

    def is_last(self, at: int) -> bool:
        return at < len(self.kinds) and self.kinds[at]["word"] == self.last

    @property
    def in_order(self) -> list[int]:
        """The places of its kinds as players list them, with what is none of them at the end."""
        return [*sorted(range(len(self.kinds)), key=self.is_last), len(self.kinds)]


def cards(total: int) -> str:
    return ngettext("%(total)s card", "%(total)s cards", total) % {"total": total}


def tidy(data: dict, about) -> dict:
    """What a deck says of itself, without what its game doesn't know."""
    game, data = Game("", about(data.get("game", ""))), dict(data)
    if data.get("format") not in {CUSTOM, *game.types}:
        data.pop("format", None)
    if data.get("format") != CUSTOM:
        data.pop("format_name", None)
    chosen = data.pop("colors", ())
    colors = [color for color in game.colors if color in chosen]
    return data | ({"colors": colors} if colors else {})
