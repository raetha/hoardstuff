"""Finding things by words, in the database. facets.py narrows down what this finds."""

from django.db.models import Q

from . import private
from .places import Places

MOST_WORDS = 30  # of a search that are looked for. Thousands would be more than a database takes.


def matching(items, query: str, places: Places, shelves):
    """The things in these collections with every word of the query in them, as far as this person may know, or in
    the name of a place that they may see."""
    known = private.known_to(places.user, shelves) if query else Q()
    for word in query.lower().split()[:MOST_WORDS]:
        found = Q(search_text__contains=word) | known & Q(private_text__contains=word)
        items = items.filter(found | places.called(word))
    return items


def seen_in_public(items, query: str):
    """Like matching, but only in what a public page shows, so searching can't uncover the rest."""
    for word in query.split()[:MOST_WORDS]:
        items = items.filter(Q(title__icontains=word) | Q(maker__icontains=word))
    return items
