"""The page of one series in a collection, or of one artist or theme: what is there, and what is missing. And the page
that leads there for the kinds that don't say so by themselves."""

from collections import Counter, defaultdict
from urllib.parse import urlencode

from django.contrib import messages
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff import lookup
from hoardstuff.asked import kept, page_of

from . import looks, series
from .access import open_collection
from .models import ADDS, Collection, CollectionType, Item
from .wording import said

A_PAGE = 60  # of what is missing
LISTS = 30  # sets, runs, themes or artists on a page


def _address(shelf, key: str, by: str = "", **more) -> str:
    asked = {"by": by, "series": key, **more}
    return f"{reverse('series', args=[shelf.pk])}?{urlencode({k: v for k, v in asked.items() if v})}"


def _by(asked) -> str:
    return "maker" if asked.get("by") == "maker" else ""


def _label(shelf, by: str) -> str:
    """What the page calls it: a series, a set, a theme or an artist."""
    return str(series.BY_MAKER.get(shelf.type.lookup, _("Made by"))) if by else said(shelf.type.series_label)


def _known(shelf, spot, layout) -> dict:
    """What finds a missing thing among the sources, by the names of what a search can be narrowed by."""
    member, kinds = spot.member, CollectionType.Lookup
    match shelf.type.lookup:
        case kinds.LEGO:
            return {"number": member.number}
        case kinds.COMICS:
            return {"title": layout.name, "number": member.number}
        case kinds.CARDS:
            return {"title": member.title, "publisher": layout.name, "number": member.number}
        case kinds.SCREEN:
            return {"title": member.title, "maker": member.maker, "year": member.year}
    return {"title": member.title, "maker": member.maker or (layout.name if layout.by else "")}


def _to_add(shelf, spot, layout) -> str:
    """Where someone who found a missing thing adds it, with what is known about it filled in."""
    if not layout.listed:  # only its number is known
        first = next((item for each in layout.spots for item in each.items), None)
        known = {"series": layout.name, "series_number": spot.member.number, "maker": first.maker if first else ""}
        return f"{reverse('item_new', args=[shelf.pk])}?{urlencode(known)}"
    known = urlencode({name: value for name, value in _known(shelf, spot, layout).items() if value})
    return f"{reverse('item_find', args=[shelf.pk])}?{known}#results"


def _to_wish(shelf, spot, layout) -> str:
    """Where someone puts a missing thing on a wish list of their own, which they can do without adding rights."""
    member = spot.member
    title = member.title if layout.listed else f"{layout.name} {member.number}"
    if layout.listed and shelf.type.lookup == CollectionType.Lookup.CARDS:
        title = f"{title} ({layout.name} {member.number})"
    elif layout.listed and shelf.type.lookup == CollectionType.Lookup.LEGO:
        title = f"{title} ({member.number})"
    maker = member.maker or (layout.name if layout.by else "")
    known = {"title": title, "maker": maker, "year": member.year, "type": shelf.type.slug}
    return f"{reverse('wish_start')}?{urlencode({name: value for name, value in known.items() if value})}"


def _uncounted(kind: str) -> str:
    """Why some of what a source lists doesn't count."""
    match kind:
        case "cards":
            return _("Their numbers are past the size printed on the set, so they aren't counted.")
        case "lego":
            return _("These have no pieces, such as books and key rings, so they aren't counted.")
        case "music":
            return _("Live albums, compilations, EPs and the like aren't counted.")
    return _("These have no whole number in the series, so they aren't counted.")


def missing_page(request, pk):
    """The sets, runs, themes or artists in a collection, to pick one and see what is missing from it."""
    shelf = open_collection(request.user, pk)
    if (by := series.way_of(shelf)) is None:
        raise Http404
    named, things = defaultdict(Counter), shelf.items.order_by()
    if by:
        for name in things.exclude(maker="").values_list("maker", flat=True):
            named[series.maker_key(name)][name] += 1
    else:
        for key, name in things.exclude(series_key="").values_list("series_key", "series"):
            named[key][name] += 1
    lists = [(at, names) for at, names in sorted(named.items()) if not by or at not in series.NOBODY]
    page = page_of(request, lists, LISTS)
    layouts = series.lay_out(request.user, shelf, [at for at, _names in page], by=by)
    can_ask = shelf.role in ADDS and series.can_ask(shelf, by)
    page.object_list = [
        {
            "key": at, "name": names.most_common(1)[0][0], "here": names.total(), "layout": layout,
            "href": _address(shelf, at, by), "said": bool(layout.row and layout.row.checked_at),
        }
        for at, names in page if (layout := layouts.get(at))
    ]  # fmt: skip
    context = {
        "shelf": shelf, "page": page, "by": by, "can_ask": can_ask, "kept": kept(request, "page"),
        "label": _label(shelf, by), "wall_style": looks.wall_style(shelf.wall),
    }  # fmt: skip
    return render(request, "missing.html", context)


def series_page(request, pk):
    shelf = open_collection(request.user, pk)
    key, by = request.GET.get("series", "").strip().lower(), _by(request.GET)
    layout = series.lay_out(request.user, shelf, [key], by=by).get(key) if key else None
    if layout is None or not any(spot.items for spot in layout.spots):
        raise Http404
    parts = layout.parts if shelf.type.lookup == CollectionType.Lookup.LEGO else []
    part = request.GET.get("part", "")
    if part := part if part in dict(parts) else "":
        layout = layout.only(part)
    quiet = bool(by) or series.is_quiet(shelf)
    headings = {
        "missing": _("Missing"), "coming": _("Not out yet"),
        "beside": _("Not counted") if quiet else _("Beside the series"), "left": _("Left out"),
    }  # fmt: skip
    # A theme of LEGO can lack a thousand sets, so all of these together go by the page.
    page = page_of(request, [(state, spot) for state in headings for spot in layout.of(state)], A_PAGE)
    can_add, groups = shelf.role in ADDS, []
    for state, spot in page:
        member = spot.member
        spot.look = looks.of(Item(collection=shelf, title=member.title, maker=member.maker))
        spot.add = _to_add(shelf, spot, layout) if can_add else ""
        spot.wish = _to_wish(shelf, spot, layout)
        if not groups or groups[-1][1] != state:
            groups.append((headings[state], state, []))
        groups[-1][2].append(spot)
    context = {
        "shelf": shelf, "layout": layout, "groups": groups, "can_add": can_add, "by": by, "quiet": quiet,
        "row": layout.on_shelf(shelf, together=20 if layout.total <= 100 else 1), "elsewhere": layout.of("elsewhere"),
        "can_ask": series.can_ask(shelf, by), "page": page, "kept": kept(request, "page"), "parts": parts, "part": part,
        "label": _label(shelf, by), "uncounted": _uncounted(shelf.type.lookup),
        "wall_style": looks.wall_style(shelf.wall), "said": layout.row,
        "source_name": layout.row and lookup.source_name(layout.row.source) or _("the source"),
    }  # fmt: skip
    return render(request, "series.html", context)


@require_POST
def series_change(request, pk):
    """Asks the sources, or says what should count."""
    shelf = open_collection(request.user, pk, *ADDS)
    key, by = request.POST.get("series", "")[:200], _by(request.POST)
    back = _address(shelf, key, by, part=request.POST.get("part", ""), page=request.POST.get("page", ""))
    first = series.things_of(shelf, key, by).first()
    if first is None:
        raise Http404
    if "look" in request.POST:
        try:
            row = series.look_up(shelf, key, by)
        except lookup.SourceError as exc:
            messages.error(request, str(exc))
        else:
            if not (row and row.source):
                label = _label(shelf, by).lower()
                messages.error(request, _("No source lists this %(label)s.") % {"label": label})
            else:
                messages.success(
                    request, _("This is what %(source_name)s lists.") % {"source_name": lookup.source_name(row.source)}
                )
        return redirect(back)
    with transaction.atomic():
        Collection.objects.select_for_update().get(pk=pk)  # so that two people leaving things out don't undo each other
        name = first.maker[:200] if by else first.series
        row, _made = shelf.series.get_or_create(series_key=key, by=by, defaults={"name": name})
        if "off" in request.POST or "on" in request.POST:
            row.off = "off" in request.POST
        elif leave := request.POST.get("leave"):
            layout = series.lay_out(request.user, shelf, [key], by=by)[key]
            known = {member.key for spot in layout.spots if (member := spot.member)}
            row.left_out = sorted({*row.left_out, leave} & known)
        elif count := request.POST.get("count"):
            row.left_out = [kept for kept in row.left_out if kept != count]
        row.save()
    return redirect(back)
