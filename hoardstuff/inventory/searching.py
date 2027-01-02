"""Finding things by words, in the database. facets.py narrows down what this finds."""

import re

from django.db.models import Q

from hoardstuff import seeing

from . import private
from .places import Places

MOST_WORDS = 30  # of a search that are looked for. Thousands would be more than a database takes.


def matching(items, query: str, places: Places | None, shelves, *, private_too: bool = True):
    """The things in these collections with every word of the query in them, as far as this person may know, or in
    the name of a place that they may see.

    Without *private_too* it says nothing of prices, notes and the like, not even that there is something. Without
    *places* the same goes for where a thing is."""
    known = private.known_to(places.user, shelves) if query and private_too else None
    for word in query.lower().split()[:MOST_WORDS]:
        found = Q(search_text__contains=word)
        if known is not None:
            found |= known & Q(private_text__contains=word)
        if coin := re.fullmatch(r"(\d{3,4})-([a-z]{1,2})", word):  # 1909-S: a year and a mint mark
            found |= Q(year=int(coin[1]), data__mint_mark__iexact=coin[2])
        for key in seeing.found_by(word):
            found |= Q(keywords__words__contains=f"|{key}|")
        items = items.filter(found | places.called(word) if places else found)
    return items


def seen_in_public(items, query: str):
    """Like matching, but only in what a public page shows, so searching can't uncover the rest."""
    for word in query.split()[:MOST_WORDS]:
        items = items.filter(Q(title__icontains=word) | Q(maker__icontains=word))
    return items
