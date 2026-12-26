"""What pages show of decks: those of a collection, what is in one, and the decks that a card is in."""

from functools import partial

from django.utils.translation import gettext as _

from hoardstuff.colors import text_on

from . import keeping
from .models import Deck, DeckCard

FANNED = 5  # cards to show of a deck beside its name
Board = DeckCard.Board


def _count(rows, *boards) -> int:
    return sum(row.count for row in rows if row.board in boards)


def _place(deck: Deck, row) -> int:
    """Which kind of its game a card is."""
    return deck.rules.kind_of(str(row.item.data.get("kind") or ""))


def _word(deck: Deck, row) -> str:
    return next(iter(deck.rules.kinds[_place(deck, row) :]), ("",))[0]


def _by_kind(deck: Deck, rows) -> list[dict]:
    """Cards by their kind, each with how many there are, every copy counted. Nothing when they all are the same, or
    none says what it is."""
    names = [*(name for _word, name in deck.rules.kinds), _("Other cards")]
    found: dict[int, list] = {}
    for row in rows:
        found.setdefault(_place(deck, row), []).append(row)
    if len(found) < 2:
        return []
    return [
        {"key": f"kind-{at}", "name": names[at], "rows": found[at], "total": sum(row.count for row in found[at])}
        for at in deck.rules.in_order
        if at in found
    ]


def tell_size(deck: Deck, rows) -> None:
    """Gives a deck `counted`, how many cards one plays with, every copy of them, `beside`, how many are next to
    it, and what it is."""
    deck.total = _count(rows, Board.COMMANDER, Board.MAIN)
    deck.counted = deck.rules.count(deck.format, deck.total)
    deck.beside = [
        {"name": board.label, "total": many} for board in (Board.EXTRA, Board.SIDE) if (many := _count(rows, board))
    ]
    deck.type_name = deck.rules.type_name(deck.format, deck.format_name)
    paints = deck.rules.colors
    deck.dots = [
        {"name": name, "paint": paints[name], "ink": text_on(paints[name])} for name in keeping.colors_of(deck, rows)
    ]


def counted(deck: Deck) -> Deck:
    """A deck with how many cards are in it now."""
    tell_size(deck, keeping.cards_of(deck))
    return deck


def _telling(deck: Deck, row) -> tuple:
    """For having the cards that say most about a deck first: its commander, and a land last."""
    return row.board != Board.COMMANDER, not row.item.cover, _word(deck, row) == deck.rules.last


def laid_out(user, shelf) -> list[Deck]:
    """The decks of a collection, each with a few of its cards, the commander first."""
    decks = list(shelf.decks.select_related("owner"))
    if not decks:
        return []
    rows = list(
        DeckCard.objects.here().filter(deck__collection=shelf).select_related("item").order_by("added_at", "pk")
    )
    cards = {row.item_id: row.item for row in rows}
    there = {row.pk: row.count for some in keeping.rows_of(cards.values()).values() for row in some}
    inside: dict[int, list] = {deck.pk: [] for deck in decks}
    for row in rows:
        if row.pk in there:
            row.count, row.item = there[row.pk], cards[row.item_id]
            row.item.collection = shelf
            inside[row.deck_id].append(row)
    several = len(shelf.people) > 1
    for deck in decks:
        its = inside[deck.pk]
        tell_size(deck, its)
        its.sort(key=partial(_telling, deck))
        deck.fan = [row.item for row in its[:FANNED]]
        deck.whose = deck.owner if several else None
    return decks


def kinds_of(deck: Deck, rows) -> list[dict]:
    """How many cards of each kind one plays with, the commander among them."""
    return _by_kind(deck, [row for row in rows if row.board in (Board.COMMANDER, Board.MAIN)])


def groups_of(deck: Deck, rows) -> list[dict]:
    """The parts of a deck, and the main one by kind of card, each with how many are in it."""
    found = []
    for board in (Board.COMMANDER, Board.MAIN, Board.EXTRA, Board.SIDE):
        part = [row for row in rows if row.board == board]
        whole = {"key": board.value, "name": board.label, "rows": part, "total": _count(part, board)}
        found += (_by_kind(deck, part) if board == Board.MAIN else []) or ([whole] if part else [])
    return found


def of_item(user, card) -> dict:
    """What a card's page shows: the decks it is in, and those it can go in."""
    shelf = card.collection
    if not keeping.has_decks(shelf):
        return {}
    keeping.tell(card)
    can = card.can_change(user)
    open_to = {deck.pk: deck for deck in keeping.open_decks(shelf, user)} if can else {}
    for row in card.in_decks:
        row.can_change = row.deck_id in open_to
    return {
        "has_decks": True, "in_decks": card.in_decks, "other_decks": list(open_to.values()),
        "can_start_deck": can and not open_to,
    }  # fmt: skip


def tell_takeable(user, shelf, rows, cards) -> None:
    """Gives the deck of each of these inventory.whereabouts rows `takeable`: whether this person can take all of these
    cards out of it."""
    if not any(row.cards for row in rows):
        return
    can = {card.pk for card in cards if card.collection_id == shelf.pk and card.can_change(user)}
    open_to = {deck.pk for deck in keeping.open_decks(shelf, user)}
    for row in rows:
        if row.cards:
            deck = row.cards[0].deck
            deck.takeable = deck.pk in open_to and all(one.item_id in can for one in row.cards)


def tell_found(deck: Deck, shelf, user, candidates) -> None:
    """While cards are scanned into a deck: gives each result `for_deck`, the copies here that could go in it, each with
    `free` and where the rest are."""
    own = {}
    for found in candidates:
        here = [item for item in (found.owned, *found.others) if item and item.collection_id == shelf.pk]
        found.for_deck = list({item.pk: item for item in here if item.can_change(user)}.values())
        own |= {item.pk: item for item in found.for_deck}
    rows = keeping.rows_of(own.values())
    for found in candidates:
        for item in found.for_deck:
            its = rows.get(item.pk, [])
            item.free = item.copies - sum(row.count for row in its)
            item.in_this = sum(row.count for row in its if row.deck_id == deck.pk)
            item.elsewhere_in = list(dict.fromkeys(row.deck for row in its if row.deck_id != deck.pk))
            item.away = item.copies - item.free - item.in_this
        found.for_deck = [item for item in found.for_deck if item.free or item.away]
