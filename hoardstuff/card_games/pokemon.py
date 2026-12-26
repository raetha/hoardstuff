from django.utils.translation import gettext_lazy as _
from django.utils.translation import gettext_noop

from .base import MAIN, REGULAR, CardGame, DeckType, SmallPrint

GAME = CardGame(
    # Names that are the same in every language.
    # not shown from here
    name="Pokémon",
    also=("Pokémon TCG", "Pokémon Trading Card Game"),
    # shown again
    finishes={
        REGULAR: _("Regular doesn't shine anywhere."),
        gettext_noop("Foil"): _("Foil (holo) shines in the picture only."),
        gettext_noop("Reverse holo"): _("Reverse holo shines everywhere but in the picture."),
    },
    small_print=SmallPrint(since=1995),
    tcgplayer="pokemon",
    # not shown from here
    deck_types={
        "standard": DeckType("Standard", 60, exactly=True),
        "expanded": DeckType("Expanded", 60, exactly=True),
        "gym-leader": DeckType("Gym Leader Challenge", 60, exactly=True),
    },
    # shown again
    parts=(MAIN,),
    kinds=(("pokemon", _("Pokémon")), ("trainer", _("Trainers")), ("energy", _("Energy"))),
)
