"""The card games that HoardStuff knows more of than their name. Each is a file here with a GAME, and a new file is
found by itself. What a file can say is in base.py, and how to add one in docs/card-games.md.

Nothing here imports from the rest of HoardStuff, since most of that needs this."""

import unicodedata
from importlib import import_module
from pkgutil import iter_modules

from .base import CUSTOM, REGULAR, CardGame, DeckType, SmallPrint

__all__ = ["CUSTOM", "GAMES", "REGULAR", "CardGame", "DeckType", "SmallPrint", "finishes", "of"]


def _plain(name: str) -> str:
    return "".join(letter for letter in unicodedata.normalize("NFKD", name.casefold()) if letter.isalnum())


_found = [import_module(f"{__name__}.{module.name}") for module in iter_modules(__path__) if module.name != "base"]
GAMES: dict[str, CardGame] = {module.GAME.name: module.GAME for module in _found}
_called = {_plain(name): game for game in GAMES.values() for name in (*game.also, game.name)}


def of(name: str) -> CardGame:
    """The game that is called this, or one that nothing is known of."""
    return GAMES.get(name) or _called.get(_plain(name)) or CardGame(name)


def finishes() -> list[str]:
    """Those of all games, each once."""
    return list(dict.fromkeys(finish for game in GAMES.values() for finish in game.finishes))
