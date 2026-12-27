"""Where the copies of one card are: so many in this box, so many in that one, and the rest nowhere yet.

An item is in one place, with all its copies. So cards that are kept in two boxes are two items with a count each, not
one for each card, and move() makes and fills those. The numbers here always add up to all copies that are on the
page. What someone may not know stays unsaid, as everywhere (places.py)."""

from typing import NamedTuple

from django.utils.translation import gettext as _
from django.utils.translation import pgettext

from hoardstuff.bundles import keeping as bundles

from . import copies, history, places
from .models import Item, Place


class Row(NamedTuple):
    """Some copies that are together."""

    many: int
    place: Place | None = None
    says: str = ""  # where there is no place to name
    inside: tuple = ()  # the rows of the bundle that they are in, one from each item


def tell(user, items) -> None:
    """Gives each of these `held`, what is in bundles such as decks, as bundles.holding() says it, `held_in`, their
    names, and `free`, how many are in none. A card in a deck is there, and not also in its box."""
    rows = bundles.holding(user, items)
    for item in items:
        item.held = rows.get(item.pk, [])
        item.free = item.copies - sum(many for _row, many in item.held)
        item.held_in = list(dict.fromkeys(str(row.bundle) for row, _many in item.held if row))


def of(user, items, seen: places.Places) -> list[Row]:
    """Where these copies are, for this person. Call it after tell() and seen.tell()."""
    bundled, at, without = {}, {}, {}
    for item in items:
        for row, many in item.held:
            if row:
                bundled.setdefault(row.bundle, []).append(row)
            else:
                says = _("In a place that you can't see")
                without[says] = without.get(says, 0) + many
        if not item.free:
            continue
        if item.where:
            at[item.where.pk] = at.get(item.where.pk, 0) + item.free
            continue
        whose = item.belongs_to
        if whose not in (None, user):
            says = _("With %(person)s") % {"person": whose}  # and where is for them to tell
        elif seen.hides(item):
            says = _("In a place that you can't see")
        else:
            says = _("No place yet")
        without[says] = without.get(says, 0) + item.free
    seen.tell(*bundled)
    return [
        *(
            Row(sum(row.count for row in bundled[one]), inside=tuple(bundled[one]))
            for one in sorted(bundled, key=lambda bundle: (bundle.name.casefold(), bundle.pk))
        ),
        *(Row(at[place.pk], place) for place in seen if place.pk in at),
        *(Row(many, says=says) for says, many in without.items()),
    ]


def movable(user, items, seen: places.Places) -> list[Item]:
    """Those of which this person may put some elsewhere, each with `free`, how many, and `named`, to pick it by. What
    is in a deck stays there. Call it after tell()."""
    found = []
    for item in items:
        if item.free > 0 and not item.box_id and seen.can_put(item):
            where = item.where.path if item.where else _("No place yet")
            said = ", ".join(filter(None, (where, item.told_apart)))
            item.named = pgettext("where, and how many", "%(where)s: %(many)s") % {"where": said, "many": item.free}
            found.append(item)
    return found


def move(item: Item, many: int, place: Place | None, *, by) -> Item:
    """Puts some copies of an item in another place, and gives the item that they are now. The caller asked whether
    the person may, and is in history.doing().

    Those that are in no deck are counted with the ones that are there already if nothing sets those apart, so that
    moving cards about doesn't leave a trail of items."""
    history.watch(item)
    if many >= item.copies:
        places.put([item], place)
        return item
    bundles.tell(item)
    if many <= item.free and (there := copies.alike(item, many, place, by=by)):
        history.watch(there)
        copies.hand_over(item, there, many)
        return there
    apart = copies.set_apart(item, by=by, count=many)
    apart.place = place
    apart.save()
    return apart
