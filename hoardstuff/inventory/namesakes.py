"""What else is about the same, whatever it is: the books and films of Star Wars beside its LEGO sets.

Someone who follows the name of a theme or series sees the things of that kind. This finds those of other types with
the same name in their title or series, for the end of that page. Only the name says so: no source tells that a book
and a set belong together."""

import re
from dataclasses import dataclass
from itertools import zip_longest
from urllib.parse import urlencode

from django.urls import reverse

from . import boxes, copies
from . import things as all_things
from .access import shelve
from .models import Item, _without_article

SHOWN = 12


@dataclass(frozen=True)
class Namesakes:
    name: str
    items: list[Item]

    @property
    def href(self) -> str:
        """Everything with that name, of every type."""
        return f"{reverse('search')}?{urlencode({'q': self.name})}"


def is_subject(kind) -> bool:
    """Whether who made one of these isn't a person or company but what it is about: a theme of LEGO, or a game."""
    return kind.has.in_parts or kind.has.one_card


def _finder(name: str):
    """Whether a title or a series is about this. A single word, such as City or Alien, is in many titles that have
    nothing to do with it, so a title has to begin with it."""
    whole = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")
    single = len(name.split()) == 1

    def fits(thing) -> bool:
        if thing.series and whole.search(thing.series_key):
            return True
        title = _without_article(thing.title)
        if whole.match(title) if single else whole.search(title):
            return True
        return is_subject(thing.collection.type) and _without_article(thing.maker) == name

    return fits


def of(user, name: str, kind, but=()) -> Namesakes | None:
    """The things of other types than *kind* that are about this, as far as this person sees them. *but* are the
    numbers of those that show already."""
    plain = _without_article(name)
    if len(plain) < 3:
        return None
    seen, fits, by_type = all_things.seen_by(user), _finder(plain), {}
    for thing in seen.things:
        if thing.collection.type_id != kind.pk and thing.pk not in but and fits(thing):
            by_type.setdefault(thing.collection.type_id, []).append(thing.pk)
    # One of each type in turn, so that the few that show aren't all books.
    found = [pk for row in zip_longest(*by_type.values()) for pk in row if pk][:SHOWN]
    whole = Item.objects.select_related("owner").in_bulk(found)  # one can have been removed since
    items = shelve((whole[pk] for pk in found if pk in whole), seen.shelves)
    copies.tell_whose(user, *items)
    boxes.tell(*items)
    return Namesakes(name, items) if items else None
