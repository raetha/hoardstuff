"""What pages show of decks: those of a collection, what is in one, and the decks that a card is in."""

from functools import partial

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.bundles import keeping as bundles
from hoardstuff.bundles.kinds import DECK
from hoardstuff.colors import text_on

from . import keeping
from .keeping import COMMANDER, EXTRA, MAIN, SIDE

FANNED = 5  # cards to show of a deck beside its name
PARTS = {
    COMMANDER: gettext_lazy("Commander"), MAIN: gettext_lazy("Main deck"), EXTRA: gettext_lazy("Extra deck"),
    SIDE: gettext_lazy("Sideboard"),
}  # fmt: skip


def _count(rows, *boards) -> int:
    return sum(row.count for row in rows if row.part in boards)


def _place(deck, row) -> int:
    """Which kind of its game a card is."""
    return keeping.rules(deck).kind_of(str(row.item.data.get("kind") or ""))


def _word(deck, row) -> str:
    return next(iter(keeping.rules(deck).kinds[_place(deck, row) :]), ("",))[0]


def _by_kind(deck, rows) -> list[dict]:
    """Cards by their kind, each with how many there are, every copy counted. Nothing when they all are the same, or
    none says what it is."""
    names = [*(name for _word, name in keeping.rules(deck).kinds), _("Other cards")]
    found: dict[int, list] = {}
    for row in rows:
        found.setdefault(_place(deck, row), []).append(row)
    if len(found) < 2:
        return []
    return [
        {"key": f"kind-{at}", "name": names[at], "rows": found[at], "total": sum(row.count for row in found[at])}
        for at in keeping.rules(deck).in_order
        if at in found
    ]


def tell_size(deck, rows) -> None:
    """Gives a deck `counted`, how many cards one plays with, every copy of them, `beside`, how many are next to
    it, and what it is."""
    deck.total = _count(rows, COMMANDER, MAIN)
    deck.counted = keeping.rules(deck).count(deck.says("format"), deck.total)
    deck.beside = [{"name": PARTS[part], "total": many} for part in (EXTRA, SIDE) if (many := _count(rows, part))]
    deck.type_name = keeping.rules(deck).type_name(deck.says("format"), deck.says("format_name"))
    paints = keeping.rules(deck).colors
    deck.dots = [
        {"name": name, "paint": paints[name], "ink": text_on(paints[name])} for name in keeping.colors_of(deck, rows)
    ]


def counted(deck):
    """A deck with how many cards are in it now."""
    tell_size(deck, bundles.inside_of(deck))
    return deck


def _telling(deck, row) -> tuple:
    """For having the cards that say most about a deck first: its commander, and a land last."""
    return row.part != COMMANDER, not row.item.cover, _word(deck, row) == keeping.rules(deck).last


def laid_out(user, shelf) -> list:
    """The decks of a collection, each with a few of its cards, the commander first."""
    decks = list(bundles.of_kind(DECK, shelf).select_related("owner"))
    for deck in decks:
        deck.collection = shelf
    inside = bundles.inside_all(decks)
    several = len(shelf.people) > 1
    for deck in decks:
        its = inside[deck.pk]
        tell_size(deck, its)
        its.sort(key=partial(_telling, deck))
        deck.fan = [row.item for row in its[:FANNED]]
        deck.whose = deck.owner if several else None
    return decks


def kinds_of(deck, rows) -> list[dict]:
    """How many cards of each kind one plays with, the commander among them."""
    return _by_kind(deck, [row for row in rows if row.part in (COMMANDER, MAIN)])


def groups_of(deck, rows) -> list[dict]:
    """The parts of a deck, and the main one by kind of card, each with how many are in it."""
    found = []
    for part, name in PARTS.items():
        some = [row for row in rows if row.part == part]
        whole = {"key": part, "name": name, "rows": some, "total": _count(some, part)}
        found += (_by_kind(deck, some) if part == MAIN else []) or ([whole] if some else [])
    return found


def of_item(user, card) -> dict:
    """What a card's page shows: the decks it is in, and those it can go in."""
    shelf = card.collection
    if not keeping.has_decks(shelf):
        return {}
    bundles.tell(card)
    can = card.can_change(user)
    open_to = {deck.pk: deck for deck in keeping.open_decks(shelf, user)} if can else {}
    for row in card.bundled:
        row.can_change, row.part_name = row.bundle_id in open_to, PARTS[row.part]
    return {
        "has_decks": True, "in_decks": card.bundled, "other_decks": list(open_to.values()),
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
            deck = row.cards[0].bundle
            deck.takeable = deck.pk in open_to and all(one.item_id in can for one in row.cards)


def tell_found(deck, shelf, user, candidates) -> None:
    """While cards are scanned into a deck: gives each result `for_deck`, the copies here that could go in it, each with
    `free` and where the rest are."""
    own = {}
    for found in candidates:
        here = [item for item in (found.owned, *found.others) if item and item.collection_id == shelf.pk]
        found.for_deck = list({item.pk: item for item in here if item.can_change(user)}.values())
        own |= {item.pk: item for item in found.for_deck}
    rows = bundles.rows_of(own.values())
    for found in candidates:
        for item in found.for_deck:
            its = rows.get(item.pk, [])
            item.free = item.copies - sum(row.count for row in its)
            item.in_this = sum(row.count for row in its if row.bundle_id == deck.pk)
            item.elsewhere_in = list(dict.fromkeys(row.bundle for row in its if row.bundle_id != deck.pk))
            item.away = item.copies - item.free - item.in_this
        found.for_deck = [item for item in found.for_deck if item.free or item.away]
