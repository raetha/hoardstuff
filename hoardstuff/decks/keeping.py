"""Which decks a card is in, and putting cards in and out. Everything about that is here, for pages and exports alike.

A row says how many copies of a card are in a deck. Someone can sell some of them or lower the count anywhere, so what
a row says is only taken for as many as there are, the oldest rows first. That way nothing has to be put right when
that happens, and undoing it brings the deck back too."""

from django.db import transaction

from hoardstuff.inventory.models import ADDS, CHANGES_ALL, Collection, Item, Place

from .models import Deck, DeckCard

MOST = 200  # decks in one collection


def has_decks(shelf) -> bool:
    return shelf.type.lookup == shelf.type.Lookup.CARDS and not shelf.public


def can_change(deck: Deck, user) -> bool:
    role = deck.collection.role_of(user)
    return role in CHANGES_ALL or role in ADDS and deck.owner_id == user.pk


def open_decks(shelf, user) -> list[Deck]:
    """The decks of a collection that this person can put cards in."""
    if not has_decks(shelf) or shelf.role_of(user) not in ADDS:
        return []
    decks = list(shelf.decks.select_related("owner", "place"))
    for deck in decks:
        deck.collection = shelf
    return [deck for deck in decks if can_change(deck, user)]


def rows_of(cards) -> dict[int, list[DeckCard]]:
    """Where the copies of these cards are, by the number of each. A row's `count` is how many are really in there, and
    one that has none isn't given."""
    cards = {card.pk: card for card in cards}
    rows = DeckCard.objects.here().select_related("deck")
    # A whole collection is more than a database takes as a list.
    if len(cards) > 500:
        rows = rows.filter(deck__collection__in={card.collection_id for card in cards.values()})
    else:
        rows = rows.filter(item__in=cards)
    found: dict[int, list[DeckCard]] = {}
    left = {pk: card.copies for pk, card in cards.items()}
    for row in rows.order_by("added_at", "pk"):
        if row.item_id not in left:
            continue
        row.count = min(row.count, left[row.item_id])
        left[row.item_id] -= row.count
        if row.count:
            found.setdefault(row.item_id, []).append(row)
    return found


def tell(*cards) -> dict[int, list[DeckCard]]:
    """Gives each card `in_decks`, its rows, and `free`, how many copies are in none."""
    rows = rows_of(cards)
    for card in cards:
        card.in_decks = rows.get(card.pk, [])
        card.free = card.copies - sum(row.count for row in card.in_decks)
    return rows


def holding(user, items) -> dict[int, list[tuple[DeckCard | None, int]]]:
    """How many copies of each of these are in which deck, as its row. One in a deck that this person can't see is
    None, so that the numbers still add up."""
    known = {card.collection_id for card in items}
    seen = set(Collection.objects.visible_to(user).filter(pk__in=known).values_list("pk", flat=True))
    return {
        pk: [(row if row.deck.collection_id in seen else None, row.count) for row in rows]
        for pk, rows in rows_of(items).items()
    }


def decks_by_card(shelves) -> dict[int, tuple[Deck, ...]]:
    """The decks that each card is in, for a search. A card in none isn't there."""
    known = [pk for pk, shelf in shelves.items() if has_decks(shelf)]
    if not known:
        return {}
    decks = {deck.pk: deck for deck in Deck.objects.filter(collection__in=known)}
    if not decks:
        return {}
    found: dict[int, dict] = {}
    rows = DeckCard.objects.here().filter(deck__in=decks, count__gt=0).order_by()
    for card, deck in rows.values_list("item_id", "deck_id"):
        found.setdefault(card, {})[deck] = decks[deck]
    return {card: tuple(some.values()) for card, some in found.items()}


def called(shelves, words: str) -> list[Deck]:
    """The decks with all of these words in their name."""
    known, words = [pk for pk, shelf in shelves.items() if has_decks(shelf)], words.casefold().split()
    if not known or not words:
        return []
    decks = Deck.objects.filter(collection__in=known)
    return [deck for deck in decks if all(word in deck.name.casefold() for word in words)]


def cards_of(deck: Deck) -> list[DeckCard]:
    """What is in a deck, each with its card and how many are really there."""
    rows = list(deck.cards.here().select_related("item__owner").order_by("item__sort_title", "item_id", "board"))
    cards = {row.item_id: row.item for row in rows}
    there = {row.pk: row.count for some in rows_of(cards.values()).values() for row in some}
    found = []
    for row in rows:
        if row.pk in there:
            row.count, row.item, row.deck = there[row.pk], cards[row.item_id], deck
            row.item.collection = deck.collection
            found.append(row)
    return found


def colors_of(deck: Deck, rows) -> list[str]:
    """What someone said, or else what its commander allows, or else the colors of its cards."""
    game = deck.rules
    if deck.colors or not game.colors:
        return [name for name in game.colors if name in deck.colors]
    leads = [row for row in rows if row.board == DeckCard.Board.COMMANDER]
    said = set()
    for row in leads or (row for row in rows if row.board == DeckCard.Board.MAIN):
        its = row.item.data.get("colors")
        said.update(its if isinstance(its, list) else [])
    return [name for name in game.colors if name in said and (name != game.colorless or len(said) == 1)]


# ---- putting in and taking out


def _hold(card: Item) -> list[DeckCard]:
    """The rows of a card, for changing them. Nobody else can until it is done."""
    held = Item.objects.select_for_update().get(pk=card.pk)
    card.copies = held.copies
    return settle(held)


def settle(card: Item) -> list[DeckCard]:
    """Brings the rows of a card down to what is really there, and gives them. Before there come to be more copies of
    it, or before some are put in another deck: an older row that says more would take those."""
    rows = rows_of([card]).get(card.pk, [])
    there = {row.pk: row.count for row in rows}
    for row in DeckCard.objects.here().filter(item=card):
        if row.count != there.get(row.pk, 0):
            _write(row, there.get(row.pk, 0))
    return rows


def _write(row: DeckCard, count: int) -> None:
    if count > 0:
        DeckCard.objects.filter(pk=row.pk).update(count=count)
    else:
        DeckCard.objects.filter(pk=row.pk).delete()


@transaction.atomic
def put(deck: Deck, card: Item, count: int = 1, board: str = "", *, from_others: bool = False) -> int:
    """Puts copies of a card in a deck, and says how many. Those that are in no deck go first. *from_others* also
    takes them out of the others. Without a *board* they go where such a card belongs. The caller has asked whether the
    person may."""
    board = board or deck.rules.part_for(str(card.data.get("kind") or ""))
    if card.collection_id != deck.collection_id:
        return 0
    rows = _hold(card)
    free = card.copies - sum(row.count for row in rows)
    many = min(count, free)
    if from_others:
        for row in reversed(rows):
            if many == count:
                break
            if row.deck_id != deck.pk:
                taken = min(row.count, count - many)
                _write(row, row.count - taken)
                many += taken
    if many <= 0:
        return 0
    there = next((row for row in rows if row.deck_id == deck.pk and row.board == board), None)
    DeckCard.objects.update_or_create(
        deck=deck, item=card, board=board, defaults={"count": many + (there.count if there else 0)}
    )
    return many


@transaction.atomic
def put_any(deck: Deck, card: Item, count: int = 1, board: str = "", *, from_others: bool = False) -> int:
    """Like put(), but when copies of this card that are just the same are kept in several places, any of them will do.
    Those without a place go first."""
    from hoardstuff.inventory import copies

    piles, many = copies.any_of(card), 0
    for others in (False, True) if from_others else (False,):
        for pile in piles:
            if many < count:
                many += put(deck, pile, count - many, board, from_others=others)
    return many


@transaction.atomic
def take_out(row: DeckCard, count: int | None = None) -> int:
    """Takes copies out of a deck, or all that this row has."""
    now = next((one for one in _hold(row.item) if one.pk == row.pk), None)
    if now is None:
        return 0
    count = now.count if count is None else min(count, now.count)
    _write(now, now.count - count)
    return count


@transaction.atomic
def shift(row: DeckCard, board: str, count: int | None = None) -> int:
    """Moves copies to another part of the deck."""
    if board == row.board:
        return 0
    many = take_out(row, count)
    return put(row.deck, row.item, many, board) if many else 0


# ---- for inventory/copies.py


def split(card: Item, apart: Item) -> None:
    """Some copies became a thing of their own. The decks keep those that stay, and only what doesn't fit in them any
    more goes with the others."""
    left, room = card.copies, apart.copies
    for row in card.deck_cards.order_by("added_at", "pk"):
        stays = min(row.count, left)
        goes = min(row.count - stays, room)
        left, room = left - stays, room - goes
        if stays != row.count:
            _write(row, stays)
        if goes:
            made = DeckCard.objects.create(deck_id=row.deck_id, item=apart, board=row.board, count=goes)
            DeckCard.objects.filter(pk=made.pk).update(added_at=row.added_at)


def take_over(card: Item, other: Item) -> None:
    """Two things are counted as one now, and so are their copies in each deck."""
    mine = {(row.deck_id, row.board): row for row in card.deck_cards.all()}
    for row in other.deck_cards.all():
        if there := mine.get((row.deck_id, row.board)):
            _write(there, there.count + row.count)
        else:
            DeckCard.objects.filter(pk=row.pk).update(item=card)


def move_along(person, shelf, to) -> None:
    """Someone took their cards to another collection, and so their decks."""
    decks = Deck.objects.filter(collection=shelf, owner=person)
    seen = list(Place.objects.visible_to(person).values_list("pk", flat=True))
    decks.filter(place__isnull=False).exclude(place__in=seen).update(place=None)
    decks.update(collection=to)
