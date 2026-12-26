from django.utils.translation import gettext_lazy as _
from django.utils.translation import gettext_noop

from .base import COMMANDER, MAIN, REGULAR, SIDE, CardGame, DeckType, SmallPrint

# The sets whose cards don't say which set they are from, oldest first: with a black border, and with a white one.
# The page about each at mtg.wiki and Wikipedia's "Magic: The Gathering core sets, 1993-2007" say how they differ.
BLACK = {
    "lea": _("Black border and very round corners, rounder than on any later card. No year at the bottom."),
    "leb": _("Black border and corners like on later cards. No year at the bottom."),
    "ced": _("Black border and square corners. The back says Collectors' Edition in gold."),
    "cei": _("Black border and square corners. The back says International Edition in gold."),
    "fbb": _("Black border, 1994 at the bottom, and in French, German or Italian."),
    "4bb": _("Black border, 1995 at the bottom, and in a language such as Spanish, Portuguese or Japanese."),
}
WHITE = {
    "2ed": _("White border, and the frame inside it has a slanted edge, as if it stood out. No year at the bottom."),
    "3ed": _("White border, and a flat frame with a thin black line around it. Paler colours. No year at the bottom."),
    "sum": _("White border, and 1994 at the bottom. Darker colours than Revised."),
    "4ed": _("White border, and 1995 at the bottom."),
    "5ed": _("White border, and 1997 at the bottom."),
}

GAME = CardGame(
    # Names that are the same in every language.
    # not shown from here
    name="Magic: The Gathering",
    also=("Magic", "MTG"),
    # shown again
    finishes={
        REGULAR: "",
        gettext_noop("Foil"): _("Foil shines in rainbow colours all over when you tilt the card."),
        gettext_noop("Etched foil"): _(
            "Etched foil has a fine metallic grain, mostly on the frame, that feels slightly rough and hardly mirrors."
        ),
    },
    finish_hint=_(
        "On newer cards the small print says it too: LTC ★ EN with a star is foil, LTC • EN with a dot isn't."
    ),
    look_alikes=(BLACK, WHITE),
    small_print=SmallPrint(
        since=1993,
        foil_mark=(2, 83.6, 18, 87),  # rule 213.1e
        foil_since=2014,
        # There is only a P, a date or a small mark more on a promo and on a copy in The List. Scryfall calls the first
        # otj 230p in potj, and the second usg-245.
        promo_set=r"p(\w{3,})",
        copied_number=r"(?=\d*[A-Z])([A-Z\d]{3,5})-(\w+)",
        early_sets="early-sets.bin",
    ),
    # About 1,500 cards with two sides have it as the picture of their second.
    backs=(0xD234827FFFD661B26A52485491CFAD732D4B7D88002D9E6F2DEB7CA000089E6F,),
    tcgplayer="magic",
    deck_types={
        "commander": DeckType("Commander", 100, exactly=True),
        "standard": DeckType("Standard", 60),
        "pioneer": DeckType("Pioneer", 60),
        "modern": DeckType("Modern", 60),
        "legacy": DeckType("Legacy", 60),
        "vintage": DeckType("Vintage", 60),
        "pauper": DeckType("Pauper", 60),
        "brawl": DeckType("Brawl", 60, exactly=True),
        "oathbreaker": DeckType("Oathbreaker", 60, exactly=True),
        "premodern": DeckType("Premodern", 60),
        "limited": DeckType(_("Draft or sealed"), 40),
    },
    parts=(COMMANDER, MAIN, SIDE),
    # A land that is also a creature is played as a land, and an artifact creature as a creature.
    kinds=(
        ("land", _("Lands")),
        ("creature", _("Creatures")),
        ("planeswalker", _("Planeswalkers")),
        ("battle", _("Battles")),
        ("instant", _("Instants")),
        ("sorcery", _("Sorceries")),
        ("artifact", _("Artifacts")),
        ("enchantment", _("Enchantments")),
    ),
    last="land",
    styles=("Aggro", "Midrange", "Control", "Combo", "Tempo", "Ramp", "Tribal", "Artifacts", "Tokens"),
    # Dots of our own, not the game's signs, which are its maker's.
    colors={
        gettext_noop("White"): "#f4ecc8",
        gettext_noop("Blue"): "#1b6fb3",
        gettext_noop("Black"): "#2b2523",
        gettext_noop("Red"): "#c93a26",
        gettext_noop("Green"): "#1d7a45",
        gettext_noop("Colorless"): "#b9b3ab",
    },
    colorless="Colorless",
)
