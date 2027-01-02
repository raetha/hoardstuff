"""The places someone keeps things in. What they can't see answers 404, like a collection."""

from urllib.parse import urlencode

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from hoardstuff.actions import Refused
from hoardstuff.asked import number, page_of
from hoardstuff.bundles import keeping as bundles
from hoardstuff.lending import loans

from . import history, place_actions, tags
from .access import shelve, shelves_of
from .forms import PlaceForm
from .models import Action, Item, Place
from .place_actions import open_place
from .places import Places, put
from .searching import matching

SHOWN = 100


def everywhere(request):
    """All the places someone sees, and a form to add one."""
    if request.method == "POST":
        try:
            did = place_actions.add(request.user, lambda seen: PlaceForm(request.POST, seen=seen, instance=Place()))
        except Refused as no:
            form, places = no.form, no.form.seen
        else:
            history.tell(request, did.says, did.done)
            return redirect("places")
    else:
        places = Places(request.user)
        form = PlaceForm(seen=places, instance=Place(), initial={"parent": request.GET.get("in", "")})
    places.count(Item.objects.filter(collection__in=shelves_of(request.user)))
    blocks = {}
    for place in places:
        name = (
            _("Everyone in %(family)s sees these") % {"family": place.family}
            if place.family
            else _("Only you see these")
        )
        blocks.setdefault((place.family_id or 0, name), []).append(place)
    context = {"form": form, "blocks": [{"name": key[1], "places": found} for key, found in blocks.items()]}
    return render(request, "places.html", context)


def place_new(request):
    """Adds a place, inside the one whose page it was started from."""
    places = Places(request.user)
    around = places.get(request.GET.get("in"))
    started = {"parent": around.pk if around else ""}
    if request.method == "POST":
        try:
            did = place_actions.add(
                request.user, lambda seen: PlaceForm(request.POST, seen=seen, instance=Place(), initial=started)
            )
        except Refused as no:
            form = no.form
        else:
            history.tell(request, did.says, did.done)
            return redirect("place", did.thing.parent_id) if did.thing.parent_id else redirect("places")
    else:
        form = PlaceForm(seen=places, instance=Place(), initial=started)
    return render(request, "place_new.html", {"form": form, "around": around})


def place(request, pk):
    places, here = open_place(request.user, pk)
    shelves = shelves_of(request.user)
    seen = Item.objects.filter(collection__in=shelves)
    places.count(seen)
    items = seen.filter(place__in=places.within(here), box=None).order_by("sort_title", "pk")
    page = page_of(request, items)
    shelve(page, shelves)
    places.tell(*page)
    loans.tell(request.user, *page)
    context = {"place": here, "around": here.trail[:-1], "inside": places.inside(here), "page": page}
    context["tags"] = list(here.tags.all())
    context["bundles"] = bundles.at(places.within(here), shelves)
    return render(request, "place.html", context)


def at(request, code):
    """Where a label leads: to its place or thing. A code nobody has and one on something that this person can't see
    get the same answer."""
    code = code.upper()
    if page := tags.page_of(request.user, code):
        return redirect(page)
    return redirect(f"{reverse('scan')}?{urlencode({'q': reverse('at', args=[code])})}")


def place_edit(request, pk):
    places, here = open_place(request.user, pk)  # also for the page, which doesn't show what was typed as its name
    form = PlaceForm(instance=here, seen=places)
    if request.method == "POST":
        try:
            did = place_actions.edit(
                request.user, pk, lambda seen, place: PlaceForm(request.POST, instance=place, seen=seen)
            )
        except Refused as no:
            form = no.form
        else:
            history.tell(request, did.says, did.done)
            return redirect("place", pk)
    context = {"form": form, "place": here, "around": here.trail[-2] if len(here.trail) > 1 else None}
    return render(request, "place_form.html", context | {"can_delete": places.can_delete(here)})


@require_POST
def place_delete(request, pk):
    did = place_actions.delete(request.user, pk)
    history.tell(request, did.says, did.done)
    return redirect("place", did.thing.parent_id) if did.thing.parent_id else redirect("places")


def place_fill(request, pk):
    """Puts several things in a place at once: the ticked ones, or all that the search found."""
    places, here = open_place(request.user, pk)
    shelves = shelves_of(request.user)
    query, only = request.GET.get("q", "").strip(), request.GET.get("in", "")
    only = shelves.get(number(only))
    loose = "loose" in request.GET or "find" not in request.GET
    items = Item.objects.filter(collection__in=[only] if only else shelves).exclude(place=here).select_related("owner")
    items = items.filter(box=None)  # what is in a box is where the box is
    if loose:
        items = items.filter(place=None)
    items = matching(items, query, places, shelves.values()).order_by("sort_title", "pk")
    found = [item for item in shelve(items, shelves) if places.can_put_in(item, here)]
    if request.method == "POST":
        ticked = set(request.POST.getlist("item"))
        chosen = [item for item in found if "all" in request.POST or str(item.pk) in ticked]
        with history.doing(request.user, Action.Kind.PLACE, *chosen) as done:
            put(chosen, here)
        if chosen:
            history.tell(
                request,
                ngettext("%(chosen)s thing put in %(path)s.", "%(chosen)s things put in %(path)s.", len(chosen))
                % {"chosen": len(chosen), "path": here.path},
                done,
            )
            return redirect("place", pk)
        messages.error(request, _("Tick what to put here."))
    places.tell(*found[:SHOWN])
    context = {
        "place": here, "query": query, "only": only, "loose": loose, "shelves": shelves.values(),
        "found": found[:SHOWN], "total": len(found), "more": len(found) - SHOWN, "asked": request.GET.urlencode(),
    }  # fmt: skip
    return render(request, "place_fill.html", context)
