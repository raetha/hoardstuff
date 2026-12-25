"""Picking one thing for someone out of what a search finds."""

import random

from hoardstuff.tracking.progress import NEW

from .additions import is_added


def to_pick_from(items, lent: dict, user) -> list:
    """What makes sense to suggest out of these. *lent* is what lending.loans.out() says about them.

    A series starts at its first part that is new to them. What someone else has now can't be used tonight, and a
    box set gives way to what is in it, as an expansion does to its game. When that leaves nothing, those are
    suggested after all."""
    found = _in_turn(items)
    found = [item for item in found if _at_hand(lent.get(item.pk), user)] or found
    found = [item for item in found if not item.inside] or found
    return [item for item in found if not (item.goes_along or is_added(item))] or found


def _in_turn(items) -> list:
    """Without the later parts of a series when an earlier one is new to them too."""
    first = {}
    waiting = [item for item in items if NEW in item.far and item.series_key and item.series_place is not None]
    for item in waiting:
        series = (item.collection.type_id, item.series_key)
        first[series] = min(item.series_place, first.get(series, item.series_place))
    later = {item.pk for item in waiting if item.series_place > first[item.collection.type_id, item.series_key]}
    return [item for item in items if item.pk not in later]


def _at_hand(lent, user) -> bool:
    return not lent or lent.free > 0 or any(loan.borrower_id == user.pk for loan in lent.loans)


def one_of(items, seen: list[int]):
    """Any of these, but none of the *seen* before all others had their turn. Never the last one twice in a row."""
    fresh = [item for item in items if item.pk not in seen] or [item for item in items if item.pk != seen[-1]]
    return random.choice(fresh or items)
