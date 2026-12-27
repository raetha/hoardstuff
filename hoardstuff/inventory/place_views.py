"""The places someone keeps things in. What they can't see answers 404, like a collection."""

from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from hoardstuff.asked import number, page_of
from hoardstuff.bundles.models import Bundle
from hoardstuff.lending import loans

from . import history, tags
from .access import shelve, shelves_of
from .forms import PlaceForm
from .models import Action, Item, Place
from .places import Places, put, take_away
from .searching import matching

SHOWN = 100


def open_place(user, pk) -> tuple[Places, Place]:
    places = Places(user)
    if found := places.get(pk):
        return places, found
    raise Http404


def everywhere(request):
    """All the places someone sees, and a form to add one."""
    places = Places(request.user)
    form = PlaceForm(request.POST or None, seen=places, instance=Place(), initial={"parent": request.GET.get("in", "")})
    if form.is_valid():
        with transaction.atomic():
            made = form.save()
        messages.success(request, _("%(made)s added.") % {"made": made})
        return redirect("places")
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
    context["decks"] = Bundle.objects.filter(place__in=places.within(here), collection__in=shelves)
    return render(request, "place.html", context)


def at(request, code):
    """Where a label leads: to its place or thing. A code nobody has and one on something that this person can't see
    get the same answer."""
    code = code.upper()
    if page := tags.page_of(request.user, code):
        return redirect(page)
    return redirect(f"{reverse('scan')}?{urlencode({'q': reverse('at', args=[code])})}")


def place_edit(request, pk):
    places, here = open_place(request.user, pk)
    name = here.name
    form = PlaceForm(request.POST or None, instance=here, seen=places)
    if form.is_valid():
        with transaction.atomic():
            form.save()
        messages.success(request, _("Saved."))
        return redirect("place", pk)
    here.name = name  # not what was typed, which may be refused
    context = {"form": form, "place": here, "around": here.trail[-2] if len(here.trail) > 1 else None}
    return render(request, "place_form.html", context | {"can_delete": places.can_delete(here)})


@require_POST
def place_delete(request, pk):
    places, here = open_place(request.user, pk)
    if not places.can_delete(here):
        raise PermissionDenied
    with transaction.atomic():
        take_away(here)
    messages.success(request, _("%(name)s deleted.") % {"name": here.name})
    return redirect("place", here.parent_id) if here.parent_id else redirect("places")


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
    found = [item for item in shelve(items, shelves) if places.can_put(item)]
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
