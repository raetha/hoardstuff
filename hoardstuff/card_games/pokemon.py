from django.utils.translation import gettext_lazy as _

from .base import MAIN, CardGame, DeckType

GAME = CardGame(
    name="Pokémon",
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
