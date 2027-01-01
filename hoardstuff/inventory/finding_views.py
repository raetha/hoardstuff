"""Search, and statistics. Both look across every collection someone can see."""

from urllib.parse import urlencode

from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse

from hoardstuff import siteconfig
from hoardstuff.asked import number, numbers, page_of
from hoardstuff.bundles import keeping as bundles
from hoardstuff.lending import loans
from hoardstuff.lists.keeping import open_lists
from hoardstuff.seeing import phrases
from hoardstuff.tracking import progress

from . import boxes, columns, copies, facets, namesakes, picking, private, statistics, subjects
from . import things as all_things
from .access import shelve
from .finding import SORTS, Found, in_order
from .models import Item
from .places import Places

FEW = 6  # choices to show of each facet before "more"
MOST = 200
OF_A_TYPE, OF_ONE = 12, 60  # things to show of each type that matches, and when there is only one type


def search(request):
    found = Found(request.user, request.GET)
    query, mine, ranges = found.query, found.shelves, found.ranges
    choices = found.choices()
    sort = request.GET.get("sort", "title")
    sort = sort if sort in SORTS else "title"
    page = page_of(request, in_order(found.items, sort))
    # One can have been removed since it was found.
    whole = Item.objects.select_related("box", "owner").in_bulk([item.pk for item in page])
    page.object_list = shelve((whole[item.pk] for item in page if item.pk in whole), mine)
    copies.tell_whose(request.user, *page.object_list)
    boxes.tell(*page.object_list)
    loans.tell(request.user, *page.object_list)
    # What the form keeps while its own boxes are changed.
    own = {"q", "sort", "page", *(f"{end}.{r.key}" for r in ranges for end in ("from", "to"))}
    chips = found.chips(choices)
    context = {
        "query": query, "page": page, "chips": chips, "kept": found.address().removeprefix("?"),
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
        "asked": request.GET.urlencode(), "your_lists": open_lists(request.user),
        "bundles": bundles.called(mine, query) if page.number == 1 else [],
        "namesakes": _namesakes(request.user, found, choices) if len(chips) == 1 and page.number == 1 else None,
        "in_pictures": page.number == 1 and len(chips) == 1 and phrases.can_find(query),
    }  # fmt: skip
    return render(request, "search.html", context)


def matching(request):
    """Everything that matches a keyword, a theme or a series, by type."""
    name = subjects.name_of(request.GET.get("name", "").strip())
    if not name:
        return redirect("search")
    groups = subjects.groups(request.user, name)
    most = OF_ONE if len(groups) == 1 else OF_A_TYPE
    shown = [thing.pk for group in groups for thing in group.things[:most]]
    whole = Item.objects.select_related("box", "owner").in_bulk(shown)  # one can have been removed since
    items = shelve(whole.values(), all_things.seen_by(request.user).shelves)
    copies.tell_whose(request.user, *items)
    boxes.tell(*items)
    everything = f"{reverse('search')}?{urlencode({'matching': name})}"
    for group in groups:
        group.items = [whole[thing.pk] for thing in group.things[:most] if thing.pk in whole]
        for item in group.items:
            item.match = group.matches[item.pk]
        group.more = group.total > most
        group.href = f"{everything}&{urlencode({'type': group.kind.slug})}"
    context = {
        "name": name, "groups": groups, "total": sum(group.total for group in groups), "everything": everything,
        "collections": len({thing.collection_id for group in groups for thing in group.things}),
    }  # fmt: skip
    return render(request, "matching.html", context)


def _namesakes(user, found: Found, choices):
    """What other types have of the one theme, game or series that was asked for, and nothing else."""
    kind = found.items[0].collection.type if found.items else None
    for facet, options in choices if kind else ():
        chosen = [option.name for option in options if option.on]
        if chosen and (facet.key == "series" or facet.key == "maker" and subjects.is_subject(kind)):
            return namesakes.of(user, chosen[0], kind, but={item.pk for item in found.items})
    return None


def pick(request):
    """Suggests one of the things that a search finds. Asked without a thing, it goes to one, so that going back and
    reloading show the same. `seen` in the address are the ones suggested before."""
    asked = request.GET.copy()
    shown, seen = asked.pop("it", [""])[-1], numbers(asked.pop("seen", []))[-MOST:]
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


def statistics_page(request):
    named = request.GET.get("in", "")
    seen = all_things.seen_by(request.user)
    everything = seen.shelves
    if number(named) in everything:
        shelves = {number(named): everything[number(named)]}
    elif named in ("", "all"):
        shelves = everything
    else:
        raise Http404
    items = [thing for thing in seen.things if thing.collection_id in shelves]
    whose = (None, request.user)
    others = any(thing.belongs_to not in whose for thing in seen.things)
    scope = [("in", named)] if named.isdecimal() else []
    if not named:
        items = [item for item in items if item.belongs_to in whose]
        if others:
            scope = [("whose", str(request.user.pk)), ("whose", facets.EVERYONE)]
    context = statistics.gather(
        items, shelves.values(), viewer=request.user, scope=scope, places=Places(request.user),
        currency=siteconfig.get("currency"), by_year=request.GET.get("by") == "year",
    )  # fmt: skip
    context |= {"named": named, "shelves": list(everything.values()), "others": others or named == "all"}
    context["shelf"] = shelves[number(named)] if named.isdecimal() else None
    return render(request, "statistics.html", context)
