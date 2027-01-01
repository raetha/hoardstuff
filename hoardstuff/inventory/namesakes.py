"""What else is about the same, whatever it is: the books and films of Star Wars beside its LEGO sets.

Someone who looks at a theme or series in one collection sees the things of that kind. This finds some of those of
other types (subjects.py says which match), for the end of that page, which leads on to all of them."""

from dataclasses import dataclass
from itertools import zip_longest

from . import boxes, copies, subjects
from . import things as all_things
from .access import shelve
from .models import Item

SHOWN = 12


@dataclass(frozen=True)
class Namesakes:
    name: str
    items: list[Item]

    @property
    def href(self) -> str:
        """Everything that matches it, of every type."""
        return subjects.href(self.name)


def of(user, name: str, kind, but=()) -> Namesakes | None:
    """The things of other types than *kind* that are about this, as far as this person sees them. *but* are the
    numbers of those that show already."""
    by_type = [
        [thing.pk for thing in group.things if thing.pk not in but]
        for group in subjects.groups(user, name)
        if group.kind.pk != kind.pk
    ]
    # One of each type in turn, so that the few that show aren't all books.
    found = [pk for row in zip_longest(*by_type) for pk in row if pk][:SHOWN]
    whole = Item.objects.select_related("owner").in_bulk(found)  # one can have been removed since
    items = shelve((whole[pk] for pk in found if pk in whole), all_things.seen_by(user).shelves)
    copies.tell_whose(user, *items)
    boxes.tell(*items)
    return Namesakes(subjects.name_of(name), items) if items else None
