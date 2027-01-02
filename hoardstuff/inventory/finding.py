"""What a search comes to: the words by the database, and the rest by facets.py, over all that someone can see."""

from urllib.parse import urlencode

from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from hoardstuff import extras
from hoardstuff.bundles import keeping as bundles
from hoardstuff.lending.loans import out
from hoardstuff.lists.keeping import by_item
from hoardstuff.tracking import progress

from . import facets, identifiers, subjects, tags
from . import things as all_things
from .models import Item
from .places import Places
from .searching import matching

SORTS = {
    "title": (_("Title"), lambda i: ()),
    "maker": (_("Made by"), lambda i: (not i.maker, i.maker.casefold(), i.year or 0)),
    "old": (_("Oldest"), lambda i: (i.year is None, i.year or 0)),
    "young": (_("Most recent"), lambda i: -(i.year or -9999)),
    "new": (_("Newest here"), lambda i: -i.added_at.timestamp()),
    "got": (_("Last bought"), lambda i: -(i.acquired_on.toordinal() if i.acquired_on else 0)),
    "rating": (_("Your best rated"), lambda i: -(i.rated if i.rated is not None else -1)),
    "price": (_("Most paid"), lambda i: -(i.price if i.price is not None else -1)),
    "worth": (_("Worth the most"), lambda i: -(i.worth if i.worth is not None else -1)),
}


def in_order(items, sort: str) -> list:
    return sorted(items, key=lambda i: (SORTS[sort][1](i), i.sort_title, i.pk))


class Found(facets.Narrowed):
    """What a search comes to for one person. *asked* is its address, such as request.GET."""

    def __init__(self, user, asked):
        self.query = asked.get("q", "").strip()
        seen = all_things.seen_by(user)
        self.shelves, things, places = seen.shelves, seen.things, Places(user)
        if self.query:
            items = Item.objects.filter(collection__in=self.shelves).order_by()
            if identifier := identifiers.parse(self.query):
                items = items.filter(identifier=identifier)
            else:
                items = matching(items, self.query, places, self.shelves.values())
            fitting = set(items.values_list("pk", flat=True)) | set(tags.things_tagged(self.query))
            things = [thing for thing in things if thing.pk in fitting]
        self.about = subjects.name_of(asked.get("matching", "").strip())
        if self.about:
            finder = subjects.Finder(self.about)
            things = [thing for thing in things if finder.match(thing)]
        self.lent = out(user, things)
        named, kinds = asked.getlist("in"), asked.getlist("type")
        near = [
            shelf
            for shelf in self.shelves.values()
            if (not any(named) or str(shelf.pk) in named) and (not any(kinds) or shelf.type.slug in kinds)
        ]
        self.words = progress.words(near or self.shelves.values())
        ways = facets.facets_of(
            self.shelves.values(), places, by_item(user) if extras.is_on("lists") else {}, self.lent, asked=near,
            held=bundles.by_kind(self.shelves),
        )  # fmt: skip
        super().__init__(things, ways, facets.ranges_of(self.shelves.values()), asked)

    def chips(self, choices) -> list[tuple[str, str]]:
        shown = super().chips(choices)
        if self.about:
            without = self.address(without=[("matching", self.asked["matching"])])
            shown.insert(bool(self.query), (_("Matches %(name)s") % {"name": self.about}, without))
        return shown


def linked(item) -> dict:
    """The details of a thing that others can share, each with a link to everything that has it. What it is about leads
    to all that matches it, of any type (subjects.py)."""
    page, about = reverse("search"), {f"data.{key}" for key in subjects.fields_of(item.collection)}
    if subjects.is_subject(item.collection.type):
        about.add("maker")
    found = {}
    for facet in facets.facets_of([item.collection]):
        if facet.key == "maker" or facet.key.startswith("data."):
            found[facet.key] = [
                {"name": name, "href": f"{page}?{urlencode({facet.key: key})}"}
                for key, name in facet.read(item).items()
            ]
        if facet.key in about:
            value = item.data.get(facet.key.removeprefix("data."))  # a choice is kept in English, whatever is shown
            for one in found[facet.key]:
                one["href"] = subjects.href(value if isinstance(value, str) else one["name"])
    return found
