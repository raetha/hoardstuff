"""What goes with a thing: saying which does, and what a source lists that isn't here. additions.py does the work."""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from hoardstuff.actions import Refused
from hoardstuff.asked import number, numbers

from . import addition_actions, additions, copies, history
from .access import shelve, shelves_of
from .models import Item
from .places import Places
from .searching import matching

TO_PICK = 100  # things to tick on one page


def item_additions(request, pk):
    """Which things go with this one."""
    return _choose(request, pk, base=True)


def item_goes_with(request, pk):
    """What this thing goes with."""
    return _choose(request, pk, base=False)


def _choose(request, pk, *, base: bool):
    user, thing = request.user, addition_actions.open_it(request.user, pk)
    shelves = shelves_of(user, type=thing.collection.type_id)
    here = Item.objects.filter(collection__in=list(shelves)).select_related("owner")
    if request.method == "POST":
        try:
            if out := request.POST.get("out"):
                did = addition_actions.take_apart(user, pk, number(out), base=base)
            else:
                did = addition_actions.put_together(user, pk, numbers(request.POST.getlist("item")), base=base)
        except Refused as no:
            messages.error(request, no.says)
        else:
            history.tell(request, did.says, did.done)
        return redirect("item_additions" if base else "item_goes_with", pk)

    if base:
        had = shelve(additions.with_it(thing, shelves).select_related("owner"), shelves)
        rows = [{"title": one.called, "item": one, "can": one.can_change(user)} for one in had]
    else:
        named = additions.bases_of(thing, shelves, all_names=True)
        rows = [{"title": one.title, "item": one.base, "can": one.base is not None} for one in named]
    there = {row["item"].pk for row in rows if row["item"]}
    query = request.GET.get("q", "").strip()
    others = matching(here.exclude(pk__in=there | {pk}), query, Places(user), list(shelves.values()))
    found = shelve(others.order_by("sort_title", "pk"), shelves)
    found = [one for one in found if (not base or one.can_change(user)) and (base or not additions.is_added(one))]
    # What is on the same shelf first, and of a game's expansions those that have no game yet.
    settled = additions.along_with(shelves) if base else set()
    found.sort(key=lambda one: (one.collection_id != thing.collection_id, one.pk in settled))
    copies.tell_whose(user, *found[:TO_PICK])
    context = {
        "item": thing, "shelf": thing.collection, "base": base, "rows": rows, "found": found[:TO_PICK],
        "more": len(found) - TO_PICK, "query": query,
    }  # fmt: skip
    return render(request, "item_additions.html", context)


@require_POST
def additions_change(request, pk):
    """Asks the sources, or says what should count."""
    asked = request.POST
    if "look" in asked:
        try:
            messages.success(request, addition_actions.look_up(request.user, pk).says)
        except Refused as no:
            messages.error(request, no.says)
        return redirect("item", pk)
    off = "off" in asked if "off" in asked or "on" in asked else None
    addition_actions.count(request.user, pk, off=off, leave=asked.get("leave", ""), again=asked.get("count", ""))
    return redirect("item", pk)
