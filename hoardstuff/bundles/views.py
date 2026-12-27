"""Putting a thing in a bundle, such as a deck, and taking it out, from HoardStuff's own pages. The pages of the bundles
themselves are their plugin's."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff import popups
from hoardstuff.asked import how_many, number, numbers
from hoardstuff.inventory import copies
from hoardstuff.inventory.access import open_collection, open_to_change
from hoardstuff.inventory.models import ADDS
from hoardstuff.plugins import running

from . import keeping, kinds, showing
from .models import Bundle, Inside


def _open(request, shelf, pk: int) -> Bundle:
    """One that this person can put things in."""
    bundle = get_object_or_404(Bundle, pk=pk, collection=shelf)
    bundle.collection = shelf
    kind = kinds.of(bundle)
    if not kind.holds or not kind.fits(shelf):
        raise Http404
    if not keeping.can_change(bundle, request.user):
        raise PermissionDenied
    return bundle


def _put(request, bundle: Bundle, item, count: str | None) -> bool:
    """Any copies of it will do, and those that are in another one too."""
    part = running.part_for(request, bundle, item)
    if keeping.put_any(bundle, item, how_many(count, copies.MOST), part, from_others=True):
        messages.success(request, _("%(thing)s is in %(where)s now.") % {"thing": item.called, "where": bundle})
        return True
    messages.error(request, bundle.words.all_in % {"thing": item.called})
    return False


@require_POST
def put(request, pk: int, bundle: int):
    """Puts a thing that is here already in the bundle that someone is scanning things into."""
    into = _open(request, open_collection(request.user, pk, *ADDS), bundle)
    item, after = open_to_change(request.user, number(request.POST.get("item"))), redirect("item_find", pk)
    if not _put(request, into, item, request.POST.get("copies")):
        return after
    return popups.says(after, "_added.html", {"item": item, "into": showing.counted(request, into), "put": True})


@require_POST
def item_into(request, pk: int):
    """From the page of a thing: puts it in one, or takes it out."""
    item = open_to_change(request.user, pk)
    shelf = open_collection(request.user, item.collection_id, *ADDS)
    if out := numbers(request.POST.getlist("out")):
        _take_out(request, item, shelf, out)
    else:
        _put(request, _open(request, shelf, number(request.POST.get("into"))), item, request.POST.get("count"))
    return redirect("item", pk)


def _take_out(request, item, shelf, out: list[int]) -> None:
    # Several, when copies from more than one place are in one.
    its = Q(item=item) | (Q(item__card_key=item.card_key, item__collection=shelf) if item.card_key else Q())
    rows = list(Inside.objects.here().filter(its, pk__in=out).select_related("bundle__owner", "item__owner"))
    if not rows:
        raise Http404
    for row in rows:
        row.bundle.collection = row.item.collection = shelf
        if not keeping.can_change(row.bundle, request.user) or not row.item.can_change(request.user):
            raise PermissionDenied
    for row in rows:
        keeping.take_out(row)
    messages.success(request, _("%(thing)s is out of %(where)s.") % {"thing": item.called, "where": rows[0].bundle})
