"""Search, and statistics. Both look across every collection someone can see."""

from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from hoardstuff import siteconfig

from . import boxes, collecting, copies, facets, identifiers, statistics
from .models import Item
from .places import Places
from .views import PER_PAGE, _collections, _matching

FEW = 6  # choices to show of each facet before "more"
MOST = 200
SORTS = {
    "title": (_("Title"), lambda i: ()),
    "maker": (_("Made by"), lambda i: (not i.maker, i.maker.casefold(), i.year or 0)),
    "old": (_("Oldest"), lambda i: (i.year is None, i.year or 0)),
    "young": (_("Most recent"), lambda i: -(i.year or -9999)),
    "new": (_("Newest here"), lambda i: -i.added_at.timestamp()),
    "got": (_("Last bought"), lambda i: -(i.acquired_on.toordinal() if i.acquired_on else 0)),
    "price": (_("Most paid"), lambda i: -(i.price if i.price is not None else -1)),
    "worth": (_("Worth the most"), lambda i: -(i.worth if i.worth is not None else -1)),
}


def _shelves(user, named=()) -> dict:
    """The collections to look in, by number: not those of a type someone turned off, unless they name one."""
    off = collecting.turned_off(user)
    return {s.pk: s for s in _collections(user) if s.type_id not in off or str(s.pk) in named}


def in_order(items, sort: str) -> list:
    return sorted(items, key=lambda i: (SORTS[sort][1](i), i.sort_title, i.pk))


class Found(facets.Narrowed):
    """What a search comes to for one person. *asked* is its address, such as request.GET."""

    def __init__(self, user, asked):
        from hoardstuff.lending.loans import out
        from hoardstuff.lists.keeping import by_item

        self.query = asked.get("q", "").strip()
        self.shelves = _shelves(user, asked.getlist("in"))
        places = Places(user)
        items = Item.objects.filter(collection__in=self.shelves)
        if identifier := identifiers.parse(self.query):
            items = items.filter(identifier=identifier)
        else:
            items = _matching(items, self.query, places, self.shelves.values())
        things = facets.things(items, self.shelves, user)
        ways = facets.facets_of(self.shelves.values(), places, by_item(user), out(user, things))
        super().__init__(things, ways, facets.ranges_of(self.shelves.values()), asked)


def search(request):
    from hoardstuff.lending import loans
    from hoardstuff.lists.models import ThingList

    found = Found(request.user, request.GET)
    query, mine, ranges = found.query, found.shelves, found.ranges
    choices = found.choices()
    sort = request.GET.get("sort", "title")
    sort = sort if sort in SORTS else "title"
    page = Paginator(in_order(found.items, sort), PER_PAGE).get_page(request.GET.get("page"))
    whole = Item.objects.select_related("box").in_bulk([item.pk for item in page])
    page.object_list = [whole[item.pk] for item in page]
    for item in page.object_list:
        item.collection = mine[item.collection_id]
    copies.tell_whose(request.user, *page.object_list)
    boxes.tell(*page.object_list)
    loans.tell(request.user, *page.object_list)
    # What the form keeps while its own boxes are changed.
    own = {"q", "sort", "page", *(f"{end}.{r.key}" for r in ranges for end in ("from", "to"))}
    context = {
        "query": query, "page": page, "chips": found.chips(choices), "kept": found.address().removeprefix("?"),
        "facets": [
            {"facet": facet, "first": options[:FEW], "rest": options[FEW:MOST], "open": any(o.on for o in options)}
            for facet, options in choices
        ],
        "ranges": [
            {"range": r, "from": request.GET.get(f"from.{r.key}", ""), "to": request.GET.get(f"to.{r.key}", "")}
            for r in ranges
            if r.key in found.between or any(r.read(item) is not None for item in found.items)
        ],
        "between": bool(found.between),
        "hidden": [(key, value) for key, values in request.GET.lists() if key not in own for value in values],
        "sort": sort, "sorts": [(key, label) for key, (label, _) in SORTS.items()],
        "asked": request.GET.urlencode(), "your_lists": ThingList.objects.filter(owner=request.user),
    }  # fmt: skip
    return render(request, "search.html", context)


def linked(item) -> dict:
    """The details of a thing that others can share, each with a link to everything that has it."""
    page = reverse("search")
    found = {}
    for facet in facets.facets_of([item.collection]):
        if facet.key == "maker" or facet.key.startswith("data."):
            found[facet.key] = [
                {"name": name, "href": f"{page}?{urlencode({facet.key: key})}"} for key, name in facet.read(item)
            ]
    return found


def _has_others(user, shelves: dict) -> bool:
    """Whether anything in these collections is someone else's, by the rule of Item.belongs_to."""
    theirs = [pk for pk, shelf in shelves.items() if not shelf.joint and shelf.owner_id != user.pk]
    return (
        Item.objects.filter(collection__in=shelves)
        .filter(Q(owner__isnull=False) & ~Q(owner=user) | Q(owner=None, collection__in=theirs))
        .exists()
    )


def statistics_page(request):
    named = request.GET.get("in", "")
    everything = _shelves(request.user, [named])
    if named.isdecimal() and int(named) in everything:
        shelves = {int(named): everything[int(named)]}
    elif named in ("", "all"):
        shelves = everything
    else:
        raise Http404
    items = facets.things(Item.objects.filter(collection__in=shelves), shelves, request.user)
    others = _has_others(request.user, everything)
    scope = [("in", named)] if named.isdecimal() else []
    if not named:
        items = [item for item in items if item.belongs_to in (None, request.user)]
        if others:
            scope = [("whose", str(request.user.pk)), ("whose", facets.EVERYONE)]
    context = statistics.gather(
        items, shelves.values(), viewer=request.user, scope=scope, places=Places(request.user),
        currency=siteconfig.get("currency"), by_year=request.GET.get("by") == "year",
    )  # fmt: skip
    context |= {"named": named, "shelves": list(everything.values()), "others": others or named == "all"}
    context["shelf"] = shelves[int(named)] if named.isdecimal() else None
    return render(request, "statistics.html", context)
