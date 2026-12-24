"""Search, and statistics. Both look across every collection someone can see."""

from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from hoardstuff import siteconfig

from . import boxes, collecting, columns, copies, facets, identifiers, picking, private, statistics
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
    "rating": (_("Your best rated"), lambda i: -(i.rated if i.rated is not None else -1)),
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
        from hoardstuff.tracking import progress

        self.query = asked.get("q", "").strip()
        self.shelves = _shelves(user, asked.getlist("in"))
        places = Places(user)
        items = Item.objects.filter(collection__in=self.shelves)
        if identifier := identifiers.parse(self.query):
            items = items.filter(identifier=identifier)
        else:
            items = _matching(items, self.query, places, self.shelves.values())
        things = facets.things(items, self.shelves, user)
        self.lent = out(user, things)
        named, kinds = asked.getlist("in"), asked.getlist("type")
        near = [
            shelf
            for shelf in self.shelves.values()
            if (not any(named) or str(shelf.pk) in named) and (not any(kinds) or shelf.type.slug in kinds)
        ]
        self.words = progress.words(near or self.shelves.values())
        ways = facets.facets_of(self.shelves.values(), places, by_item(user), self.lent, asked=near)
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


def pick(request):
    """Suggests one of the things that a search finds. Asked without a thing, it goes to one, so that going back and
    reloading show the same. `seen` in the address are the ones suggested before."""
    from hoardstuff.lending import loans
    from hoardstuff.tracking import progress

    asked = request.GET.copy()
    shown, seen = asked.pop("it", [""])[-1], [int(pk) for pk in asked.pop("seen", []) if pk.isdecimal()][-MOST:]
    for name in ("sort", "page"):
        asked.pop(name, None)
    found = Found(request.user, asked)
    could = picking.to_pick_from(found.items, found.lent, request.user)
    thing = next((item for item in found.items if str(item.pk) == shown), None)
    if could and not thing:
        thing = picking.one_of(could, seen)
        return redirect(
            f"{reverse('pick')}?" + urlencode([*_pairs(asked), *(("seen", pk) for pk in seen), ("it", thing.pk)])
        )
    new_only = found.picked["far"] == {progress.NEW}
    offers_new = found.splits("far", progress.NEW)
    chips = [  # without what the choice beside it already says
        chip
        for chip in found.chips(found.choices(only_picked=True))
        if not (new_only and offers_new and chip[1] == found.address(without=[("far", progress.NEW)]))
    ]
    context = {
        "total": len(could), "chips": chips, "asked": asked.urlencode(), "new_only": new_only, "thing": None,
        "offers_new": offers_new, "new": found.words[progress.NEW],
        "any_href": "?" + urlencode([pair for pair in _pairs(asked) if pair[0] != "far"]),
        "new_href": "?" + urlencode([*(pair for pair in _pairs(asked) if pair[0] != "far"), ("far", progress.NEW)]),
    }  # fmt: skip
    if thing:
        whole = Item.objects.select_related("box", "owner").get(pk=thing.pk)
        whole.collection = found.shelves[whole.collection_id]
        private.withhold(request.user, whole)
        boxes.tell(whole)
        copies.tell_whose(request.user, whole)
        Places(request.user).tell(whole)
        loans.tell(request.user, whole)
        columns.fill([whole])
        seen = [pk for pk in seen if pk != whole.pk] + [whole.pk]
        context |= {
            "thing": whole, "summary": next((d["value"] for d in whole.details if d["key"] == "summary"), ""),
            "steps": [found.words[step] for step in thing.far], "rated": thing.rated,
            "another": "?" + urlencode([*_pairs(asked), *(("seen", pk) for pk in seen)]),
        }  # fmt: skip
    return render(request, "pick.html", context)


def _pairs(asked) -> list[tuple[str, str]]:
    return [(key, value) for key, values in asked.lists() for value in values if value]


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
