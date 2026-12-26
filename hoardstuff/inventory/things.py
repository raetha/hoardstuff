"""Everything someone can see, at once, for search and statistics.

Those read thousands of things to show a hundred, so a Thing only has what they ask about, and takes far less time
and room than an Item. What this person may not know about one is already left out. They are kept in memory until
something in the database changes (hoardstuff/kept.py), so that each next filter, page or order is quick."""

from dataclasses import dataclass

from django.contrib.auth import get_user_model

from hoardstuff import kept

from . import additions, copies, private, seasons, values
from .access import shelves_of
from .models import Collection, Item

# What is read of each. Not its notes or its text for searching.
COLUMNS = (
    "pk", "collection_id", "title", "maker", "year", "series", "series_number", "series_key", "series_place", "data",
    "owner_id", "place_id", "condition", "copies", "signed", "work_key", "identifier", "source", "source_id",
    "acquired_on", "store", "price", "value", "valued_on", "sort_title", "added_at", "box_id",
)  # fmt: skip
TOLD = (  # by _tell below
    "collection", "belongs_to", "inside", "goes_along", "again", "elsewhere", "seasons_missing", "rated", "far",
    "withheld", "market", "seen",
)  # fmt: skip


class Thing:
    """An item, as far as search and statistics need it. Its details mean what they do on Item."""

    __slots__ = (*COLUMNS, *TOLD, *(name for name in private.BLANK if name not in COLUMNS))

    door = None
    worth = Item.worth
    worth_on = Item.worth_on
    href = Item.href

    def __init__(self, *found):
        for name, value in zip(COLUMNS, found, strict=True):
            setattr(self, name, value)
        self.withheld, self.market = False, None


@dataclass(frozen=True)
class Seen:
    shelves: dict[int, Collection]
    things: list[Thing]  # in the order of their titles


@kept.until_changed(most=4)
def seen_by(user) -> Seen:
    """What someone can see. Everyone who asks gets the same ones, so nothing here may be changed."""
    from hoardstuff.seeing import keeping
    from hoardstuff.tracking import progress

    shelves = shelves_of(user)
    here = Item.objects.filter(collection__in=shelves)
    things = [Thing(*row) for row in here.values_list(*COLUMNS)]
    owners = get_user_model().objects.in_bulk({thing.owner_id for thing in things} - {None})
    boxes, along = {thing.box_id for thing in things}, additions.along_with(shelves)
    keywords = keeping.by_item(shelves)
    for thing in things:
        thing.seen = keywords.get(thing.pk, ())
        shelf = thing.collection = shelves[thing.collection_id]
        thing.belongs_to = owners.get(thing.owner_id) or (None if shelf.joint else shelf.owner)
        thing.goes_along = thing.pk in along
        thing.inside = int(thing.pk in boxes)  # that it has any is enough here
    private.withhold(user, *things)
    values.tell(user, *things)
    copies.mark(things)
    seasons.mark(things)
    progress.tell(user, things)
    return Seen(shelves, things)
