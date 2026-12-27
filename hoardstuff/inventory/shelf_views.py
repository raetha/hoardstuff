"""The page of a collection, for its people and for a public link."""

from urllib.parse import urlencode

from django.contrib.auth.decorators import login_not_required
from django.db.models import Case, Count, Q, When, Window
from django.db.models.functions import RowNumber
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff import public_links
from hoardstuff.asked import kept, page_of
from hoardstuff.bundles import keeping as bundles
from hoardstuff.bundles.kinds import BOOK
from hoardstuff.lending import loans
from hoardstuff.plugins import running
from hoardstuff.tracking.accounts import signs

from . import additions, boxes, columns, copies, facets, looks, narrowing, private, sections, slots
from . import series as whole_series
from .access import open_collection, open_public, shelve, shelves_of
from .models import Collection, Item
from .places import Places
from .searching import matching, seen_in_public
from .wording import said

SORTS = {
    "title": (gettext_lazy("Title"), ["sort_title", "pk"]),
    "maker": ("", ["maker", "year", "sort_title"]),
    "year": (gettext_lazy("Year"), ["year", "sort_title"]),
    "new": (gettext_lazy("Newest here"), ["-added_at", "-pk"]),
    # What isn't in a series comes after all that are.
    "series": ("", [Case(When(series_key="", then=1), default=0), *whole_series.IN_ORDER]),
}
REMEMBERED = 60  # collections to know the last view of
SETS_A_PAGE, OF_A_SET = 8, 24  # a set of cards can have hundreds, and only its first ones fit beside its name
NARROWS = ("part", "view", "sort", "q", "only", "whose", "where", "series", "page", "year")


IN_EDITIONS = ["work_key", "year", "pk"]


def collection(request, pk):
    shelf = open_collection(request.user, pk)
    signs(request.user, [shelf])
    return _collection_page(request, shelf)


@login_not_required
def public(request, token):
    return public_links.unlisted(_collection_page(request, open_public(token)))


def _view_asked(request, shelf, twice) -> tuple[str, dict, dict]:
    """How to show this collection, the ways there are, and which have nothing to show. *twice* are its things that
    someone has more of."""
    flat, asked_for = shelf.type.has.flat, request.GET.get("view")
    view = asked_for or _last_view(request, shelf) or shelf.usual_view
    missing = {"series": not shelf.items.exclude(series_key="").exists(), "editions": not twice.exists()}
    views = looks.views_of(shelf.type)
    # Only what has a spine stands on a shelf, unless its owner wants the others there too.
    missing |= {"shelf": flat and shelf.usual_view != "shelf", "album": not flat and shelf.usual_view != "album"}
    if shelf.public:
        views.pop("books", None)  # what someone is after is for those they share with
        for key in running.views_of(shelf.type):
            views.pop(key, None)
    if view not in views or missing.get(view) and not asked_for:  # such as when its last series is gone
        view = shelf.usual_view
    if asked_for:
        _remember_view(request, shelf, view)
    return view, {key: label for key, label in views.items() if key == view or not missing.get(key)}, missing


def _in_place(items, shelf, places, where: str) -> tuple:
    """The things kept in a place, the place that was meant, and all places to choose from. A public page has none."""
    used = places.used_by(shelf.items) if places else []
    if used and where == "none":
        return items.filter(places.without()), where, used
    if places and (place := places.get(where)):
        return items.filter(place__in=places.within(place)), where, used
    return items, "", used


def _of_person(items, shelf, people, whose: str) -> tuple:
    """The things of one person, or of everyone together, and whose were meant."""
    if whose == "everyone" and shelf.joint and people:
        return items.filter(owner=None), whose
    if whose in {str(person.pk) for person in people}:
        unmarked = Q(owner=None) if whose == str(shelf.owner_id) and not shelf.joint else Q(pk=None)
        return items.filter(Q(owner=whose) | unmarked), whose
    return items, ""


def _collection_page(request, shelf):
    flat, twice = shelf.type.has.flat, _in_editions(request.user, shelf)
    view, views, missing = _view_asked(request, shelf, twice)
    usual_sort = shelf.type.has.sorted_by
    sort = request.GET.get("sort", usual_sort)
    sort = sort if sort in SORTS else usual_sort
    query = request.GET.get("q", "").strip()
    only = request.GET.get("only", "")

    places = None if shelf.public else Places(request.user)
    items = shelf.items.all()
    items = seen_in_public(items, query) if shelf.public else matching(items, query, places, [shelf])
    items, where, used = _in_place(items, shelf, places, request.GET.get("where", ""))
    parts = sections.Sections(shelf)
    part = parts.get(request.GET.get("part", ""))
    if part:
        items = items.filter(parts.within(part))
    if (field := shelf.type.filter_field) and parts and parts.way == f"data.{field['key']}":
        field = None  # the sections are the same choice
    if field and only in field["options"]:
        items = items.filter(**{f"data__{field['key']}": only})
    else:
        only = ""
    picks = narrowing.picks_of(shelf, request.GET)
    for pick in picks:
        items = items.filter(pick.fits)
    picked = any(pick.chosen for pick in picks)
    people = [] if shelf.public else shelf.people
    items, whose = _of_person(items, shelf, people, request.GET.get("whose", ""))
    series = request.GET.get("series", "").strip().lower()
    # Whatever else was picked, the choice stays where it is. Only a game has sets of its own.
    sets_in = _sets_in(shelf.items.all()) if shelf.type.series_label == "Set" else []
    several_sets = len(sets_in) > 1
    if several_sets and part:
        sets_in = _sets_in(shelf.items.filter(parts.within(part)))
    if series:
        items = items.filter(series_key=series)
    if view == "series":
        items = items.exclude(series_key="")
    if view == "editions":
        # Everything someone can see of a work that is in here, also what stands in other collections.
        here = items.filter(work_key__in=twice.values("work_key")).order_by().values("work_key")
        items = _alongside(request.user, shelf).filter(work_key__in=here)
    if not (query or series or picked or view in ("series", "editions")):
        items = items.filter(box=None)  # what is in a box isn't on the shelf by itself, but can be found
        items = additions.standing(items, shelf)
    # In a table and among editions, each copy has a line of its own, for what sets it apart.
    every, piled = items, view not in ("list", "editions")
    if piled:
        items = copies.piles(items, shelf, newest=sort == "new")
    order = (
        whole_series.IN_ORDER if series or view == "series" else IN_EDITIONS if view == "editions" else SORTS[sort][1]
    )
    sizes = {}
    if view == "series" and flat:
        page, sizes = _page_of_sets(request, items)
    else:
        page = page_of(request, items.select_related("owner", "box").order_by(*order))
    elsewhere = {}
    if any(item.collection_id != shelf.pk for item in page):
        elsewhere = shelves_of(request.user, type=shelf.type_id)
    shelve(page, elsewhere | {shelf.pk: shelf})
    boxes.tell(*page)
    additions.tell(*page)
    if piled:
        copies.tell_piled(page, every, shelf)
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
        narrowed = query or only or whose or where or picked
        gaps = not (shelf.public or narrowed or whole_series.is_quiet(shelf))
        sets = _in_sets(request.user, shelf, page, sizes, gaps=gaps)
    own_view = view in running.views_of(shelf.type)
    landing = (
        parts and view != "books" and not own_view and not picked and not any(name in request.GET for name in NARROWS)
    )
    # The same things as a search, which says some of it in other words. See facets.py.
    asked = {"in": shelf.pk, "q": query, "whose": whose, "place": where if where != "none" else "", "series": series}
    if part:
        asked |= parts.asked(part)
    for pick in picks:
        asked |= pick.asked
    if only:
        asked[f"data.{field['key']}"] = facets.plain(only)
    own = {"maker": said(shelf.type.maker_label) or _("Made by"), "series": said(shelf.type.series_label)}
    sorts = [(key, label or own[key]) for key, (label, _by) in SORTS.items() if not missing.get(key) or key == sort]
    outside = shelf.items.filter(box=None)
    total, standing = outside.count(), additions.standing(outside, shelf).count() if shelf.type.additions else None
    standing = copies.piles(outside, shelf).count() if standing is None else standing
    books = bundles.of_kind(BOOK, shelf).order_by("created_at", "pk")
    return render(
        request,
        "collection.html",
        {
            "shelf": shelf, "wall_style": looks.wall_style(shelf.wall), "page": page, "view": view, "views": views,
            "quiet": whole_series.is_quiet(shelf),
            "set_view": shelf.usual_view if shelf.usual_view in ("covers", "album", "shelf") else "covers",
            "has_missing": not shelf.public and whole_series.way_of(shelf) is not None,
            "series": series, "sets": sets, "sets_in": sets_in if several_sets else [],
            "sections": parts, "part": part,
            "landing": parts.with_things() if landing else [],
            "books": slots.lay_out(request.user, shelf, books) if view == "books" else [],
            "own_view": own_view, "shown": running.view(request, shelf, view) if own_view else "",
            "has_books": "books" in views, "picks": picks,
            "sort": sort, "sorts": sorts, "query": query, "only": only, "field": field,
            "kept": kept(request, "page", "view"),
            "total": standing, "along": total - standing if shelf.type.additions else 0,
            "inside": shelf.items.exclude(box=None).count(),
            "whose": whose, "where": where, "used": used,
            "several": urlencode({name: value for name, value in asked.items() if value}),
            "people": people if len(people) > 1 else [], **table,
        },
    )  # fmt: skip


def _last_view(request, shelf) -> str:
    """The view someone last picked for this collection. What suits books says nothing about coins."""
    return "" if shelf.public else request.session.get("views", {}).get(str(shelf.pk), "")


def _remember_view(request, shelf, view: str) -> None:
    if not shelf.public and _last_view(request, shelf) != view:
        known = request.session.get("views", {})
        known.pop(str(shelf.pk), None)
        request.session["views"] = dict([*known.items(), (str(shelf.pk), view)][-REMEMBERED:])


def _sets_in(items) -> list[tuple[str, str]]:
    """The sets that these things are from, as (key, name)."""
    return list(dict(items.exclude(series_key="").order_by("series_key").values_list("series_key", "series")).items())


def _page_of_sets(request, items):
    """A page of sets with the first things of each, and how many each has."""
    page = page_of(request, items.order_by("series_key").values("series_key").annotate(size=Count("pk")), SETS_A_PAGE)
    sizes = {row["series_key"]: row["size"] for row in page}
    nth = Window(RowNumber(), partition_by="series_key", order_by=whole_series.IN_ORDER)
    first = items.filter(series_key__in=sizes).annotate(nth=nth).filter(nth__lte=OF_A_SET)
    page.object_list = list(first.select_related("owner", "box").order_by(*whole_series.IN_ORDER))
    return page, sizes


def _in_sets(user, shelf, page, sizes: dict[str, int], *, gaps: bool) -> list[dict]:
    """The things on this page by series, with *gaps* for what is missing from each. *sizes* tells how many there are
    of a series that isn't on the page as a whole."""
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
        total = sizes.get(key, len(items))
        found.append({"key": key, "name": items[0].series, "total": total, "row": row, "layout": layout})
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
