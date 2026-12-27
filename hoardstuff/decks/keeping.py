"""What is particular to decks among the bundles that hold things: hoardstuff/bundles/."""

from hoardstuff import card_games
from hoardstuff.bundles import keeping as bundles
from hoardstuff.bundles.kinds import DECK

COMMANDER, MAIN, EXTRA, SIDE = "commander", "main", "extra", "side"  # the parts of a deck


def rules(deck) -> card_games.CardGame:
    """What there is to know about its game."""
    return card_games.of(deck.says("game"))


def has_decks(shelf) -> bool:
    return DECK.fits(shelf)


def open_decks(shelf, user) -> list:
    """The decks of a collection that this person can put cards in."""
    return bundles.open_to(DECK, shelf, user)


def part_for(deck, card) -> str:
    """Where such a card belongs."""
    return rules(deck).part_for(str(card.data.get("kind") or ""))


def put(deck, card, count: int = 1, part: str = "", *, from_others: bool = False) -> int:
    """As bundles.put(). Without a part, a card goes where such a card belongs."""
    return bundles.put(deck, card, count, part or part_for(deck, card), from_others=from_others)


def put_any(deck, card, count: int = 1, part: str = "", *, from_others: bool = False) -> int:
    return bundles.put_any(deck, card, count, part or part_for(deck, card), from_others=from_others)


def colors_of(deck, rows) -> list[str]:
    """What someone said, or else what its commander allows, or else the colors of its cards."""
    game, chosen = rules(deck), deck.data.get("colors") or ()
    if chosen or not game.colors:
        return [name for name in game.colors if name in chosen]
    leads = [row for row in rows if row.part == COMMANDER]
    said = set()
    for row in leads or (row for row in rows if row.part == MAIN):
        its = row.item.data.get("colors")
        said.update(its if isinstance(its, list) else [])
    return [name for name in game.colors if name in said and (name != game.colorless or len(said) == 1)]
