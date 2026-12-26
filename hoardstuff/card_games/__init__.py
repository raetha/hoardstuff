"""The card games that HoardStuff knows more of than their name. Each is a file here with a GAME, and a new file is
found by itself."""

from importlib import import_module
from pkgutil import iter_modules

from .base import CUSTOM, CardGame, DeckType

__all__ = ["CUSTOM", "GAMES", "CardGame", "DeckType", "of"]

_found = [import_module(f"{__name__}.{module.name}") for module in iter_modules(__path__) if module.name != "base"]
GAMES: dict[str, CardGame] = {module.GAME.name: module.GAME for module in _found}


def of(name: str) -> CardGame:
    """The game that is called this, or one that nothing is known of."""
    return GAMES.get(name) or CardGame(name)
