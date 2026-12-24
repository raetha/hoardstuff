"""The places someone keeps things in. What they can't see answers 404, like a collection."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from . import collecting
from .forms import PlaceForm
from .models import Item, Place
from .places import Places, take_away
from .views import PER_PAGE, _collections, _matching

SHOWN = 100


def _open(user, pk) -> tuple[Places, Place]:
    places = Places(user)
    if found := places.get(pk):
        return places, found
    raise Http404


def _shelves(user) -> dict:
    """The collections whose things a place shows this person, by number."""
    return {shelf.pk: shelf for shelf in _collections(user).exclude(type__in=collecting.turned_off(user))}


def everywhere(request):
    """All the places someone sees, and a form to add one."""
    places = Places(request.user)
    form = PlaceForm(request.POST or None, seen=places, instance=Place(), initial={"parent": request.GET.get("in", "")})
    if form.is_valid():
        with transaction.atomic():
            made = form.save()
        messages.success(request, _("%(made)s added.") % {"made": made})
        return redirect("places")
    places.count(Item.objects.filter(collection__in=_shelves(request.user)))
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
    from hoardstuff.lending import loans

    places, here = _open(request.user, pk)
    shelves = _shelves(request.user)
    seen = Item.objects.filter(collection__in=shelves)
    places.count(seen)
    items = seen.filter(place__in=places.within(here), box=None).order_by("sort_title", "pk")
    page = Paginator(items, PER_PAGE).get_page(request.GET.get("page"))
    for item in page:
        item.collection = shelves[item.collection_id]
    places.tell(*page)
    loans.tell(request.user, *page)
    context = {"place": here, "around": here.trail[:-1], "inside": places.inside(here), "page": page}
    return render(request, "place.html", context)


def at(request, code):
    """Where a label leads. A code nobody has and a place this person can't see get the same answer."""
    if found := Places(request.user).labelled(code):
        return redirect("place", found.pk)
    raise Http404


def place_edit(request, pk):
    places, here = _open(request.user, pk)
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
    places, here = _open(request.user, pk)
    if not places.can_delete(here):
        raise PermissionDenied
    with transaction.atomic():
        take_away(here)
    messages.success(request, _("%(name)s deleted.") % {"name": here.name})
    return redirect("place", here.parent_id) if here.parent_id else redirect("places")


def place_fill(request, pk):
    """Puts several things in a place at once: the ticked ones, or all that the search found."""
    places, here = _open(request.user, pk)
    shelves = _shelves(request.user)
    query, only = request.GET.get("q", "").strip(), request.GET.get("in", "")
    only = shelves.get(int(only)) if only.isdecimal() else None
    loose = "loose" in request.GET or "find" not in request.GET
    items = Item.objects.filter(collection__in=[only] if only else shelves).exclude(place=here).select_related("owner")
    items = items.filter(box=None)  # what is in a box is where the box is
    if loose:
        items = items.filter(place=None)
    found = []
    for item in _matching(items, query, places, shelves.values()).order_by("sort_title", "pk"):
        item.collection = shelves[item.collection_id]
        if places.can_put(item):
            found.append(item)
    if request.method == "POST":
        ticked = set(request.POST.getlist("item"))
        chosen = [item.pk for item in found if "all" in request.POST or str(item.pk) in ticked]
        moved = Item.objects.filter(Q(pk__in=chosen) | Q(box__in=chosen))
        moved.update(place=here, changed_at=timezone.now())
        if chosen:
            messages.success(
                request,
                ngettext("%(chosen)s thing put in %(path)s.", "%(chosen)s things put in %(path)s.", len(chosen))
                % {"chosen": len(chosen), "path": here.path},
            )
            return redirect("place", pk)
        messages.error(request, _("Tick what to put here."))
    places.tell(*found[:SHOWN])
    context = {
        "place": here, "query": query, "only": only, "loose": loose, "shelves": shelves.values(),
        "found": found[:SHOWN], "total": len(found), "more": len(found) - SHOWN, "asked": request.GET.urlencode(),
    }  # fmt: skip
    return render(request, "place_fill.html", context)
