"""Where the copies of one card are: so many in this box, so many in that one, and the rest nowhere yet.

An item is in one place, with all its copies. So cards that are kept in two boxes are two items with a count each, not
one for each card, and move() makes and fills those. The numbers here always add up to all copies that are on the
page. What someone may not know stays unsaid, as everywhere (places.py)."""

from typing import NamedTuple

from django.utils.translation import gettext as _
from django.utils.translation import pgettext

from . import copies, history, places
from .models import Item, Place


class Row(NamedTuple):
    """Some copies that are together."""

    many: int
    place: Place | None = None
    says: str = ""  # where there is no place to name


def in_decks(user, items) -> dict[int, list[tuple]]:
    """What decks hold of each of these: {number of the item: [(deck, how many)]}, with None for a deck that this
    person may not see. A card in a deck is there, and not also in its box. Decks fill this in."""
    return {}


def of(user, items, seen: places.Places) -> list[Row]:
    """Where these copies are, for this person. Call it after seen.tell()."""
    held, at, without = in_decks(user, items), {}, {}
    rows = []
    for item in items:
        left = item.copies
        for deck, many in held.get(item.pk, []):
            rows.append(Row(many, says=str(deck) if deck else _("In a deck")))
            left -= many
        if not left:
            continue
        if item.where:
            at[item.where.pk] = at.get(item.where.pk, 0) + left
            continue
        whose = item.belongs_to
        if whose not in (None, user):
            says = _("With %(person)s") % {"person": whose}  # and where is for them to tell
        elif seen.hides(item):
            says = _("In a place that you can't see")
        else:
            says = _("No place yet")
        without[says] = without.get(says, 0) + left
    found = [Row(at[place.pk], place) for place in seen if place.pk in at]
    return [*found, *rows, *(Row(many, says=says) for says, many in without.items())]


def movable(user, items, seen: places.Places) -> list[Item]:
    """Those of which this person may put some elsewhere, each with `free`, how many, and `named`, to pick it by."""
    held, found = in_decks(user, items), []
    for item in items:
        item.free = item.copies - sum(many for _deck, many in held.get(item.pk, []))
        if item.free > 0 and not item.box_id and seen.can_put(item):
            where = item.where.path if item.where else _("No place yet")
            said = ", ".join(filter(None, (where, item.told_apart)))
            item.named = pgettext("where, and how many", "%(where)s: %(many)s") % {"where": said, "many": item.free}
            found.append(item)
    return found


def move(item: Item, many: int, place: Place | None, *, by) -> None:
    """Puts some copies of an item in another place. The caller asked movable(), and is in history.doing().

    They are counted with the ones that are there already if nothing sets those apart, so that moving cards about
    doesn't leave a trail of items."""
    history.watch(item)
    if many >= item.copies:
        places.put([item], place)
    elif there := copies.alike(item, many, place, by=by):
        history.watch(there)
        copies.hand_over(item, there, many)
    else:
        apart = copies.set_apart(item, by=by, count=many)
        apart.place = place
        apart.save()
