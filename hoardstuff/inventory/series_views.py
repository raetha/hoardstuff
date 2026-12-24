"""The page of one series in a collection: what is there, and what is missing."""

from urllib.parse import urlencode

from django.contrib import messages
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff import lookup

from . import looks, series
from .access import open_collection
from .models import ADDS, Collection, CollectionType, Item


def _to_page(shelf, key: str):
    return redirect(f"{reverse('series', args=[shelf.pk])}?{urlencode({'series': key})}")


def _to_add(shelf, spot, layout) -> str:
    """Where someone who found a missing thing adds it, with what is known about it filled in."""
    member = spot.member
    if not layout.listed:  # only its number is known
        first = next((item for each in layout.spots for item in each.items), None)
        known = {"series": layout.name, "series_number": member.number, "maker": first.maker if first else ""}
        return f"{reverse('item_new', args=[shelf.pk])}?{urlencode(known)}"
    known = {"title": member.title, "maker": member.maker}
    if shelf.type.lookup == CollectionType.Lookup.SCREEN:
        known["year"] = member.year or ""
    known = urlencode({name: value for name, value in known.items() if value})
    return f"{reverse('item_find', args=[shelf.pk])}?{known}#results"


def _to_wish(shelf, spot, layout) -> str:
    """Where someone puts a missing thing on a wish list of their own, which they can do without adding rights."""
    member = spot.member
    title = member.title if layout.listed else f"{layout.name} {member.number}"
    known = {"title": title, "maker": member.maker, "year": member.year, "type": shelf.type.slug}
    return f"{reverse('wish_start')}?{urlencode({name: value for name, value in known.items() if value})}"


def series_page(request, pk):
    shelf = open_collection(request.user, pk)
    key = request.GET.get("series", "").strip().lower()
    layout = series.lay_out(request.user, shelf, [key]).get(key) if key else None
    if layout is None or not any(spot.items for spot in layout.spots):
        raise Http404
    can_add = shelf.role in ADDS
    for spot in layout.of("missing", "coming", "beside", "left"):
        member = spot.member
        spot.look = looks.of(Item(collection=shelf, title=member.title, maker=member.maker))
        spot.add = _to_add(shelf, spot, layout) if can_add else ""
        spot.wish = _to_wish(shelf, spot, layout)
    groups = [
        (_("Missing"), "missing", layout.of("missing")),
        (_("Not out yet"), "coming", layout.of("coming")),
        (_("Beside the series"), "beside", layout.of("beside")),
        (_("Left out"), "left", layout.of("left")),
    ]
    context = {
        "shelf": shelf, "layout": layout, "groups": [group for group in groups if group[2]], "can_add": can_add,
        "row": layout.on_shelf(shelf, together=20), "elsewhere": layout.of("elsewhere"),
        "can_ask": series.can_ask(shelf),
        "wall_style": looks.wall_style(shelf.wall), "said": layout.row,
        "source_name": layout.row and lookup.source_name(layout.row.source) or _("the source"),
    }  # fmt: skip
    return render(request, "series.html", context)


@require_POST
def series_change(request, pk):
    """Asks the sources, or says what should count."""
    shelf = open_collection(request.user, pk, *ADDS)
    key = request.POST.get("series", "")[:200]
    first = shelf.items.filter(series_key=key).first() if key else None
    if first is None:
        raise Http404
    if "look" in request.POST:
        try:
            row = series.look_up(shelf, key)
        except lookup.SourceError as exc:
            messages.error(request, str(exc))
        else:
            if not (row and row.source):
                messages.error(request, _("No source lists this series."))
            else:
                messages.success(
                    request, _("This is what %(source_name)s lists.") % {"source_name": lookup.source_name(row.source)}
                )
        return _to_page(shelf, key)
    with transaction.atomic():
        Collection.objects.select_for_update().get(pk=pk)  # so that two people leaving things out don't undo each other
        row, _made = shelf.series.get_or_create(series_key=key, defaults={"name": first.series})
        if "off" in request.POST or "on" in request.POST:
            row.off = "off" in request.POST
        elif leave := request.POST.get("leave"):
            known = {
                member.key for spot in series.lay_out(request.user, shelf, [key])[key].spots if (member := spot.member)
            }
            row.left_out = sorted({*row.left_out, leave} & known)
        elif count := request.POST.get("count"):
            row.left_out = [kept for kept in row.left_out if kept != count]
        row.save()
    return _to_page(shelf, key)
