"""The card games that HoardStuff knows more of than their name. Each is a package that adds to card games, and what it
says is made into a CardGame here. The marketplace's docs/card-games.md says how to add one."""

from django.utils.functional import lazystr

from hoardstuff import packages

from .base import REGULAR, CardGame, SmallPrint

__all__ = ["GAMES", "REGULAR", "CardGame", "SmallPrint", "made_from", "of"]


class _Said:
    """A word of a package, in the language of whoever is looking by the time it shows."""

    def __init__(self, word: str, package: str):
        self.word, self.package = word, package

    def __str__(self) -> str:
        from hoardstuff.inventory.wording import said  # it needs the apps to be there

        return str(said(self.word, self.package))


def _said(word: str, package: str):
    return lazystr(_Said(word, package)) if word else ""


def made_from(spec: dict) -> CardGame:
    """The game that a package describes."""
    package = spec["package"]
    name, *also = spec["is"]["maker"]
    finish = spec.get("choices", {}).get("finish", {})
    scanning = spec.get("plugins", {}).get("card-scanning", {})
    printed = dict(scanning.get("small_print", {}))
    if "foil_mark" in printed:
        printed["foil_mark"] = tuple(printed["foil_mark"])
    return CardGame(
        name=name,
        also=tuple(also),
        finishes={one: _said(how, package) for one, how in finish.get("options", {}).items()},
        finish_hint=_said(finish.get("hint", ""), package),
        look_alikes=tuple(
            {code: _said(how, package) for code, how in group.items()} for group in scanning.get("look_alikes", ())
        ),
        small_print=SmallPrint(**printed),
        backs=tuple(int(one, 16) for one in scanning.get("backs", ())),
        tcgplayer=spec.get("services", {}).get("tcgplayer", ""),
    )


TYPE = "card-games"
GAMES: dict[str, CardGame] = {
    game.name: game for game in (made_from(package.spec) for package in packages.SUBTYPES if package.spec["of"] == TYPE)
}


def of(name: str) -> CardGame:
    """The game that is called this, or one that nothing is known of."""
    if name in GAMES:
        return GAMES[name]
    package = packages.subtype(TYPE, lambda way: name if way == "maker" else "")
    return GAMES[package.spec["is"]["maker"][0]] if package else CardGame(name)
