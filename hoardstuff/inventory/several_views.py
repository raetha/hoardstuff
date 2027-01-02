"""The pages for changing several things at once: tick them, then say what changes. several.py does the work.

What was ticked travels in the page as one field, not in the session, so that two tabs can't mix up their things."""

from django.contrib import messages
from django.http import QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from hoardstuff.actions import Refused
from hoardstuff.asked import number, numbers

from . import copies, history, removing, several, several_actions
from .finding import Found
from .models import Item
from .places import Places
from .several_forms import ChangeForm, RemoveSeveralForm

SHOWN = 300  # things to tick on one page


def _back(asked: QueryDict) -> str:
    """The page someone came from: a collection, a list, or a search."""
    for key, page in (("in", "collection"), ("list", "list")):
        if len(asked) == 1 and len(found := asked.getlist(key)) == 1 and found[0].isdecimal() and len(found[0]) < 19:
            return reverse(page, args=[found[0]])
    return f"{reverse('search')}?{asked.urlencode()}"


def pick(request):
    """Everything that a search finds, to tick. A collection and a list get here as a search for what is in them."""
    found = Found(request.user, request.GET)
    items = sorted(found.items, key=lambda item: (item.sort_title, item.pk))
    whole = Item.objects.select_related("box", "owner").in_bulk([item.pk for item in items[:SHOWN]])
    shown = [whole[item.pk] for item in items[:SHOWN] if item.pk in whole]
    places_seen = Places(request.user)
    for item in shown:
        item.collection = found.shelves[item.collection_id]
        item.theirs = not item.can_change(request.user)
        item.can_tell = item.theirs and not item.box_id and places_seen.can_tell(item)
    copies.tell_whose(request.user, *shown)
    asked = request.GET.copy()
    asked.pop("page", None)
    context = {
        "query": found.query, "items": shown, "total": len(items), "more": len(items) - len(shown),
        "chips": found.chips(found.choices()), "asked": asked.urlencode(), "back": _back(asked),
        "hidden": [(key, value) for key, values in asked.lists() if key != "q" for value in values],
        "most": several.MOST, "too_many": len(items) > several.MOST,
    }  # fmt: skip
    return render(request, "several.html", context)


@require_POST
def change(request):
    """What to do with the ticked things, and doing it."""
    asked = QueryDict(request.POST.get("asked", ""))
    do = request.POST.get("do", "")
    if "items" in request.POST:
        wanted = numbers(request.POST["items"].split(","))
    elif "all" in request.POST:
        wanted = [item.pk for item in Found(request.user, asked).items]
    else:
        wanted = numbers(request.POST.getlist("item"))
    again = f"{reverse('several')}?{asked.urlencode()}"
    try:
        things = several_actions.open_things(request.user, wanted)
    except Refused as no:
        messages.error(request, no.says)
        return redirect(again)
    user, form, leaving, did = request.user, None, None, None
    try:
        if do == "change":
            did = several_actions.change(user, wanted, lambda here: ChangeForm(request.POST, things=here, user=user))
        elif do == "move":
            did = several_actions.move(user, wanted, number(request.POST.get("to", "")))
        elif do == "remove":
            did = several_actions.remove(user, wanted, lambda: RemoveSeveralForm(request.POST))
    except Refused as no:
        if no.form is None:
            messages.error(request, no.says)
        elif do == "change":
            form = no.form
        else:
            leaving = no.form
    if did:
        for says in did.but:
            messages.error(request, says)
        if did.says:
            history.tell(request, did.says, did.done)
        return redirect(_back(asked))
    form = form or ChangeForm(request.POST if do == "change" else None, things=things, user=user)
    leaving = leaving or RemoveSeveralForm(initial={"why": removing.BIN, "on": timezone.localdate()})
    can = [thing for thing in things if thing.can_change(user)]
    context = {
        "things": things, "total": len(things), "can": len(can), "theirs": len(things) - len(can),
        "items": ",".join(str(thing.pk) for thing in things), "asked": asked.urlencode(), "again": again,
        "form": form, "leaving": leaving, "targets": several.targets_of(user, things),
        "takes_along": any(thing.collection.type.additions for thing in things),
        "boxes": any(thing.contents.all() for thing in can), "open": do,
    }  # fmt: skip
    return render(request, "several_change.html", context)


@require_POST
def put_back(request):
    """Puts back the ticked things of what was removed."""
    here = "let_go" if "let_go" in request.POST else "bin"
    try:
        did = several_actions.put_back(request.user, numbers(request.POST.getlist("item")), let_go=here == "let_go")
    except Refused as no:
        messages.error(request, no.says)
    else:
        history.tell(request, did.says, did.done)
    return redirect(here)
