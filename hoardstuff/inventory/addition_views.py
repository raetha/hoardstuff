"""What goes with a thing: saying which does, and what a source lists that isn't here. additions.py does the work."""

from django.contrib import messages
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from hoardstuff import lookup
from hoardstuff.asked import number, numbers

from . import additions, copies, history, several
from .access import open_to_change, shelve, shelves_of
from .models import Action, AdditionList, Item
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
    user, thing = request.user, open_to_change(request.user, pk)
    page = "item_additions" if base else "item_goes_with"
    if not thing.collection.type.additions:
        raise Http404
    shelves = shelves_of(user, type=thing.collection.type_id)

    def pair(other) -> tuple[Item, Item]:
        """The one that goes with another, and that other one."""
        return (other, thing) if base else (thing, other)

    here = Item.objects.filter(collection__in=list(shelves)).select_related("owner")
    if request.method == "POST":
        if out := request.POST.get("out"):
            other = shelve([get_object_or_404(here, pk=number(out))], shelves)[0]
            if (one := pair(other)[0]).can_change(user):
                with history.doing(user, Action.Kind.EDIT, one) as doing, additions.by_hand(one):
                    additions.part(*pair(other))
                history.tell(request, _("They're apart now."), doing)
        else:
            ticked = shelve(here.filter(pk__in=numbers(request.POST.getlist("item"))[: several.MOST]), shelves)
            with history.doing(user, Action.Kind.EDIT) as doing:
                done = sum(_join(user, *pair(one)) for one in ticked)
            if done:
                said = ngettext("%(total)s thing put with it.", "%(total)s things put with it.", done) if base else ""
                history.tell(request, said % {"total": done} if base else _("Saved."), doing)
            else:
                messages.error(request, _("Tick what goes with it.") if base else _("Choose what it goes with."))
        return redirect(page, pk)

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


def _join(user, item: Item, base: Item) -> bool:
    if not item.can_change(user):
        return False
    with additions.by_hand(item):
        return additions.join(item, base)


@require_POST
def additions_change(request, pk):
    """Asks the sources, or says what should count."""
    thing = open_to_change(request.user, pk)
    if not thing.collection.type.additions:
        raise Http404
    if "look" in request.POST:
        if not additions.can_ask(thing):
            messages.error(request, _("No source is set up that can tell."))
            return redirect("item", pk)
        try:
            row = additions.look_up(thing)
        except lookup.SourceError as exc:
            messages.error(request, str(exc))
        else:
            if row.members:
                source = lookup.source_name(row.source)
                messages.success(request, _("This is what %(source_name)s lists.") % {"source_name": source})
            else:
                messages.error(request, _("No source lists anything that goes with it."))
        return redirect("item", pk)
    with transaction.atomic():
        Item.objects.select_for_update().get(pk=pk)  # so that two people leaving things out don't undo each other
        row, _made = AdditionList.objects.get_or_create(item=thing)
        if "off" in request.POST or "on" in request.POST:
            row.off = "off" in request.POST
        elif leave := request.POST.get("leave"):
            row.left_out = sorted({*row.left_out, leave} & {member.key for member in row.whole().members})
        elif count := request.POST.get("count"):
            row.left_out = [kept for kept in row.left_out if kept != count]
        row.save(update_fields=["off", "left_out"])
    return redirect("item", pk)
