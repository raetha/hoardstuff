"""The page of a collection, for its people and for a public link."""

from urllib.parse import urlencode

from django.contrib.auth.decorators import login_not_required
from django.db.models import Count, Q
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff import public_links
from hoardstuff.asked import kept, page_of
from hoardstuff.lending import loans
from hoardstuff.tracking.accounts import signs

from . import boxes, columns, copies, facets, looks, private
from . import series as whole_series
from .access import open_collection, open_public, shelve, shelves_of
from .models import Collection, Item
from .places import Places
from .searching import matching, seen_in_public
from .wording import said

VIEWS = {
    "shelf": gettext_lazy("Shelf"),
    "covers": gettext_lazy("Covers"),
    "list": gettext_lazy("List"),
    "series": gettext_lazy("Series"),
    "editions": gettext_lazy("Editions"),
}


SORTS = {
    "title": (gettext_lazy("Title"), ["sort_title", "pk"]),
    "maker": ("", ["maker", "year", "sort_title"]),
    "year": (gettext_lazy("Year"), ["year", "sort_title"]),
    "new": (gettext_lazy("Newest here"), ["-added_at", "-pk"]),
}


IN_EDITIONS = ["work_key", "year", "pk"]


def collection(request, pk):
    shelf = open_collection(request.user, pk)
    signs(request.user, [shelf])
    return _collection_page(request, shelf)


@login_not_required
def public(request, token):
    return public_links.unlisted(_collection_page(request, open_public(token)))


def _collection_page(request, shelf):
    view = request.GET.get("view") or (not shelf.public and request.session.get("view")) or shelf.usual_view
    twice = _in_editions(request.user, shelf)
    missing = {"series": not shelf.items.exclude(series_key="").exists(), "editions": not twice.exists()}
    views = VIEWS | {"series": _("Sets") if shelf.type.series_label == "Set" else VIEWS["series"]}
    if view not in VIEWS or missing.get(view) and "view" not in request.GET:  # remembered from another collection
        view = shelf.usual_view
    if not shelf.public and "view" in request.GET and request.session.get("view") != view:
        request.session["view"] = view
    sort = request.GET.get("sort", "title")
    sort = sort if sort in SORTS else "title"
    query = request.GET.get("q", "").strip()
    only = request.GET.get("only", "")
    whose = request.GET.get("whose", "")
    where = request.GET.get("where", "")

    places = None if shelf.public else Places(request.user)
    items = shelf.items.all()
    items = seen_in_public(items, query) if shelf.public else matching(items, query, places, [shelf])
    used = places.used_by(shelf.items) if places else []
    if used and where == "none":
        items = items.filter(places.without())
    elif places and (place := places.get(where)):
        items = items.filter(place__in=places.within(place))
    else:
        where = ""
    if (field := shelf.type.filter_field) and only in field["options"]:
        items = items.filter(**{f"data__{field['key']}": only})
    else:
        only = ""
    people = [] if shelf.public else shelf.people
    if whose == "everyone" and shelf.joint and people:
        items = items.filter(owner=None)
    elif whose in {str(person.pk) for person in people}:
        unmarked = Q(owner=None) if whose == str(shelf.owner_id) and not shelf.joint else Q(pk=None)
        items = items.filter(Q(owner=whose) | unmarked)
    else:
        whose = ""
    series = request.GET.get("series", "").strip().lower()
    if series:
        items = items.filter(series_key=series)
    if view == "series":
        items = items.exclude(series_key="")
    if view == "editions":
        # Everything someone can see of a work that is in here, also what stands in other collections.
        here = items.filter(work_key__in=twice.values("work_key")).order_by().values("work_key")
        items = _alongside(request.user, shelf).filter(work_key__in=here)
    if not query and not series and view not in ("series", "editions"):
        items = items.filter(box=None)  # what is in a box isn't on the shelf by itself, but can be found
    order = (
        whole_series.IN_ORDER if series or view == "series" else IN_EDITIONS if view == "editions" else SORTS[sort][1]
    )
    page = page_of(request, items.select_related("owner", "box").order_by(*order))
    elsewhere = {}
    if any(item.collection_id != shelf.pk for item in page):
        elsewhere = shelves_of(request.user, type=shelf.type_id)
    shelve(page, elsewhere | {shelf.pk: shelf})
    boxes.tell(*page)
    if places:
        places.tell(*page)
    if view == "editions" and not shelf.public:
        copies.tell_whose(request.user, *page)
    if not shelf.public:
        loans.tell(request.user, *page)
    table = {}
    if view == "list":
        if not shelf.public:
            private.withhold(request.user, *page)
        fixed = "" if series else sort
        table = {"columns": columns.fill(page), "headings": columns.headings(request, shelf.type.maker_label, fixed)}
    sets = []
    if view == "series":
        sets = _in_sets(request.user, shelf, page, gaps=not (shelf.public or query or only or whose or where))
    # The same things as a search, which says some of it in other words. See facets.py.
    asked = {"in": shelf.pk, "q": query, "whose": whose, "place": where if where != "none" else "", "series": series}
    if only:
        asked[f"data.{field['key']}"] = facets.plain(only)
    sorts = [(key, label or said(shelf.type.maker_label) or _("Made by")) for key, (label, _by) in SORTS.items()]
    return render(
        request,
        "collection.html",
        {
            "shelf": shelf, "wall_style": looks.wall_style(shelf.wall), "page": page, "view": view,
            "views": {key: label for key, label in views.items() if key == view or not missing.get(key)},
            "series": series, "sets": sets,
            "sort": sort, "sorts": sorts, "query": query, "only": only, "field": field,
            "kept": kept(request, "page", "view"),
            "total": shelf.items.filter(box=None).count(), "inside": shelf.items.exclude(box=None).count(),
            "whose": whose, "where": where, "used": used,
            "several": urlencode({name: value for name, value in asked.items() if value}),
            "people": people if len(people) > 1 else [], **table,
        },
    )  # fmt: skip


def _in_sets(user, shelf, page, *, gaps: bool) -> list[dict]:
    """The things on this page by series, with *gaps* for what is missing from each."""
    sets = {}
    for item in page:
        sets.setdefault(item.series_key, []).append(item)
    layouts = whole_series.lay_out(user, shelf, list(sets)) if gaps else {}
    found = []
    for key, items in sets.items():
        layout, row = layouts.get(key), items
        if layout:
            whole = layout.on_shelf(shelf)
            here = {thing.pk for thing in whole if isinstance(thing, Item) and thing.series_key == key}
            if here == {item.pk for item in items}:  # and not partly on another page
                row = whole
        found.append({"key": key, "name": items[0].series, "items": items, "row": row, "layout": layout})
    return found


def _alongside(user, shelf):
    """The things to compare editions with: of this type, in every collection someone sees. In public, only here."""
    if shelf.public:
        return shelf.items.all()
    shelves = Collection.objects.visible_to(user).filter(type=shelf.type_id).order_by()
    return Item.objects.filter(collection__in=list(shelves.values_list("pk", flat=True)))


def _in_editions(user, shelf):
    """The works in this collection that there is more than one edition of."""
    known = _alongside(user, shelf).exclude(work_key="").order_by().values("work_key")
    twice = known.annotate(times=Count("pk")).filter(times__gt=1)
    return shelf.items.filter(work_key__in=twice.values("work_key")).order_by()
