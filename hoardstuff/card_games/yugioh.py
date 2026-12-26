from django.utils.translation import gettext_lazy as _

from .base import EXTRA, MAIN, SIDE, CardGame, DeckType

GAME = CardGame(
    # Names that are the same in every language.
    # not shown from here
    name="Yu-Gi-Oh!",
    also=("Yu-Gi-Oh! TCG",),
    tcgplayer="yugioh",
    deck_types={
        "advanced": DeckType("Advanced", 40),
        "traditional": DeckType("Traditional", 40),
        "speed-duel": DeckType("Speed Duel", 20),
        "goat": DeckType("Goat", 40),
        "edison": DeckType("Edison", 40),
    },
    # shown again
    parts=(MAIN, EXTRA, SIDE),
    kinds=(("monster", _("Monsters")), ("spell", _("Spells")), ("trap", _("Traps"))),
    extra=r"\b(fusion|synchro|xyz|link)\b",
)
