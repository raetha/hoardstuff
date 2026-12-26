"""What HoardStuff knows about a card game. Every part is optional, but the name."""

import re
from dataclasses import dataclass, field

from django.utils.translation import gettext as _
from django.utils.translation import ngettext

CUSTOM = "custom"  # a type of deck that someone made up, with a name of its own
COMMANDER, MAIN, EXTRA, SIDE = "commander", "main", "extra", "side"  # the parts of a deck, as decks store them


@dataclass(frozen=True)
class DeckType:
    """A type of deck that a game has. *size* is how many cards one has as a rule: with its commander, without what is
    beside the deck. With *exactly* it is just as many, and else it can be more."""

    name: str
    size: int = 0
    exactly: bool = False


@dataclass(frozen=True)
class CardGame:
    name: str  # as the maker of its cards says it, which is how a card tells its game
    # By the key that decks store: never rename one.
    deck_types: dict[str, DeckType] = field(default_factory=dict)
    parts: tuple[str, ...] = (MAIN, SIDE)
    # The kinds of cards, each as a word and what a group of them is called. The first word that is in what a card says
    # it is, decides.
    kinds: tuple[tuple[str, str], ...] = ()
    last: str = ""  # the word of the kind that players list after all others
    extra: str = ""  # a pattern for what a card says it is, when it goes in the extra deck
    styles: tuple[str, ...] = ()  # to suggest
    colors: dict[str, str] = field(default_factory=dict)  # in the order players say them, each with the paint of a dot
    colorless: str = ""  # which of them stands for none

    def type_name(self, key: str, own: str = "") -> str:
        """What a type of deck is called. *own* is what someone calls a custom one."""
        if key == CUSTOM:
            return own or _("Custom")
        return str(self.deck_types[key].name) if key in self.deck_types else ""

    def count(self, key: str, total: int) -> str:
        """How many cards are in a deck, such as "94 of 100 cards" for a type that takes that many."""
        kind = self.deck_types.get(key)
        if kind and kind.size and (kind.exactly or total < kind.size):
            return _("%(total)s of %(size)s cards") % {"total": total, "size": kind.size}
        return ngettext("%(total)s card", "%(total)s cards", total) % {"total": total}

    def part_for(self, says: str) -> str:
        """The part of a deck that a card goes in unless someone says otherwise."""
        return EXTRA if self.extra and re.search(self.extra, says, re.IGNORECASE) else MAIN

    def kind_of(self, says: str) -> int:
        """Its place in `kinds`, or one past the end. Only the first side of a card counts, and what is before a dash:
        after that come creature types and the like."""
        says = says[:200].partition("//")[0].casefold().replace("é", "e")
        words = set(re.findall(r"[a-z]+", re.split("[—–]", says)[0]))
        return next((at for at, (word, _name) in enumerate(self.kinds) if word in words), len(self.kinds))

    @property
    def in_order(self) -> list[int]:
        """The places of its kinds as players list them, with what is none of them at the end."""
        places = sorted(range(len(self.kinds)), key=lambda at: self.kinds[at][0] == self.last)
        return [*places, len(self.kinds)]
