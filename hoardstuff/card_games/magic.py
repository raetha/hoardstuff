from django.utils.translation import gettext_lazy as _
from django.utils.translation import gettext_noop

from .base import COMMANDER, MAIN, SIDE, CardGame, DeckType

GAME = CardGame(
    # Names that are the same in every language.
    # not shown from here
    name="Magic: The Gathering",
    # shown again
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
