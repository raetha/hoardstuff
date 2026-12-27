"""The card games that HoardStuff knows more of than their name. Each is a package that adds to card games, and what it
says is made into a CardGame here. docs/card-games.md says how to add one."""

from django.utils.functional import lazystr

from hoardstuff import packages

from .base import CUSTOM, MAIN, REGULAR, SIDE, CardGame, DeckType, SmallPrint

__all__ = ["CUSTOM", "GAMES", "REGULAR", "CardGame", "DeckType", "SmallPrint", "made_from", "of"]


class _Said:
    """A word of a package, in the language of whoever is looking by the time it shows."""

    def __init__(self, word: str):
        self.word = word

    def __str__(self) -> str:
        from hoardstuff.inventory.wording import said  # it needs the apps to be there

        return str(said(self.word))


def _said(word: str):
    return lazystr(_Said(word)) if word else ""


def made_from(spec: dict) -> CardGame:
    """The game that a package describes."""
    name, *also = spec["is"]["maker"]
    finish = spec.get("choices", {}).get("finish", {})
    decks, scanning = (spec.get("plugins", {}).get(plugin, {}) for plugin in ("decks", "card-scanning"))
    printed = dict(scanning.get("small_print", {}))
    if "foil_mark" in printed:
        printed["foil_mark"] = tuple(printed["foil_mark"])
    return CardGame(
        name=name,
        also=tuple(also),
        finishes={one: _said(how) for one, how in finish.get("options", {}).items()},
        finish_hint=_said(finish.get("hint", "")),
        look_alikes=tuple(
            {code: _said(how) for code, how in group.items()} for group in scanning.get("look_alikes", ())
        ),
        small_print=SmallPrint(**printed),
        backs=tuple(int(one, 16) for one in scanning.get("backs", ())),
        tcgplayer=spec.get("services", {}).get("tcgplayer", ""),
        deck_types={
            key: DeckType(_said(one["name"]), one.get("size", 0), "exactly" in one)
            for key, one in decks.get("types", {}).items()
        },
        parts=tuple(decks.get("parts", (MAIN, SIDE))),
        kinds=tuple((kind["word"], _said(kind["name"])) for kind in decks.get("kinds", ())),
        last=decks.get("last", ""),
        extra=tuple(decks.get("extra", ())),
        styles=tuple(decks.get("styles", ())),
        colors=dict(decks.get("colors", {})),
        colorless=decks.get("colorless", ""),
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
