"""What HoardStuff knows about a card game. Every part is optional, but the name."""

import re
from dataclasses import dataclass, field

from django.templatetags.static import static
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop, ngettext

REGULAR = gettext_noop("Regular")  # the finish of a card that doesn't shine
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
class SmallPrint:
    """How to read what is printed at the bottom of a card. static/small-print.js reads it, on the phone."""

    since: int = 1990  # no card is older, so an earlier year was read wrong
    # Where a star says that this copy is a foil, and a dot that it isn't: left, top, right and bottom, in millimetres
    # from the card's top left corner. And the first year whose cards have it.
    foil_mark: tuple[float, float, float, float] | None = None
    foil_since: int = 0
    # Some printings have the set and number of another one on them. What their source calls the set of such a promo,
    # as a pattern with the printed set in it, and how it numbers one, as a pattern with the printed set and number.
    promo_set: str = ""
    copied_number: str = ""
    # The file in static/ of the small network that tells sets apart whose cards don't say which one they are from.
    early_sets: str = ""

    @property
    def for_the_phone(self) -> dict:
        about = {
            "since": self.since, "foilMark": self.foil_mark, "promoSet": self.promo_set,
            "copiedNumber": self.copied_number, "early": static(self.early_sets) if self.early_sets else "",
        }  # fmt: skip
        return {key: value for key, value in about.items() if value}


@dataclass(frozen=True)
class CardGame:
    name: str  # as the maker of its cards says it, which is how a card tells its game
    also: tuple[str, ...] = ()  # what else people call it. Capitals, accents and spaces never matter

    # ---- its cards

    # How they can shine, as cards store it, so never rename one. Each with how to see that a card has it, if it is
    # hard to tell. All games together make the choices of a card's Finish.
    finishes: dict[str, str] = field(default_factory=dict)
    finish_hint: str = ""  # said after those
    # Sets whose cards don't say which one they are from, by the code its source has for them, each with how to know
    # it. Cards in one group look the same in a photo, and those in another a little different.
    look_alikes: tuple[dict[str, str], ...] = ()
    small_print: SmallPrint = SmallPrint()
    # The fingerprints (lookup/pictures.py) of backs that many cards share, so that one tells nothing about its card.
    backs: tuple[int, ...] = ()
    tcgplayer: str = ""  # what addresses at tcgplayer.com call it, for a link to today's price

    # ---- its decks

    # By the key that decks store: never rename one.
    deck_types: dict[str, DeckType] = field(default_factory=dict)
    parts: tuple[str, ...] = (MAIN, SIDE)
    # The kinds of cards, each as a word and what a group of them is called. The first word that is in what a card says
    # it is, decides.
    kinds: tuple[tuple[str, str], ...] = ()
    last: str = ""  # the word of the kind that players list after all others
    extra: tuple[str, ...] = ()  # words for what a card says it is, when it goes in the extra deck
    styles: tuple[str, ...] = ()  # to suggest
    colors: dict[str, str] = field(default_factory=dict)  # in the order players say them, each with the paint of a dot
    colorless: str = ""  # which of them stands for none

    def how_to_tell_set(self, code: str) -> str:
        return next((str(group[code]) for group in self.look_alikes if code in group), "")

    def how_to_tell_finish(self, finishes: list[str]) -> str:
        hints = [self.finishes.get(finish, "") for finish in finishes]
        return " ".join(str(hint) for hint in [*hints, self.finish_hint] if hint)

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
        return EXTRA if set(self.extra) & set(re.findall(r"\w+", says.casefold())) else MAIN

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
