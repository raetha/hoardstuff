"""The pages for putting codes on things and places. tags.py has the rules."""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from hoardstuff.actions import Refused
from hoardstuff.asked import number, numbers

from . import copies, history, labels, tag_actions, tags
from .access import shelve, shelves_of
from .looking_up import may_scan
from .models import Item, Place, Tag
from .places import Places
from .searching import matching

SHOWN = 40


@may_scan
def item_tags(request, pk):
    """The codes on a thing, and another one for it."""
    thing = tag_actions.open_holder(request.user, item=pk)
    return _page(request, thing, reverse("item", args=[pk]))


@may_scan
def place_tags(request, pk):
    here = tag_actions.open_holder(request.user, place=pk)
    return _page(request, here, reverse("place", args=[pk]))


def _page(request, holder, back: str):
    asked, taken, problem = request.POST, None, ""
    code = tags.read(asked.get("code", "") or request.GET.get("code", ""))
    if request.method == "POST":
        if "remove" in asked:
            did = tag_actions.take_off(request.user, holder, number(asked["remove"]))
            history.tell(request, did.says, did.done)
            return redirect(_tags_of(holder))
        one = asked.get("which") == "one"
        try:
            if "make" in asked:
                did = tag_actions.make(request.user, holder, one=one)
            else:
                did = tag_actions.put_on(request.user, holder, code, one=one, instead="instead" in asked)
        except Refused as no:
            problem, taken = no.says, getattr(no, "by", None)
        else:
            history.tell(request, did.says, did.done)
            if "make" in asked:
                return redirect(_tags_of(did.thing))
            return redirect("place" if isinstance(did.thing, Place) else "item", did.thing.pk)
    is_place = isinstance(holder, Place)
    own = holder.code if is_place else next(filter(tags.OURS.fullmatch, map(str, holder.tags.all())), "")
    site = labels.site(request)
    printing = f"place={holder.pk}" if is_place else f"things={holder.pk}"
    context = {
        "holder": holder, "called": tags.called(holder), "is_place": is_place, "back": back, "code": code,
        "tags": holder.tags.all(), "problem": problem, "taken": taken, "taken_name": taken and tags.called(taken),
        "own": own, "address": labels.address(site, own) if own else "", "site": site,
        "only_here": labels.only_here(site),
        "printing": f"{reverse('labels')}?{printing}", "which": asked.get("which", "one"),
        "several": not is_place and holder.copies > 1 and not holder.box_id and holder.copies, "labels": True,
        "longest": Tag.LONGEST,
    }  # fmt: skip
    return render(request, "tags.html", context)


def _tags_of(holder) -> str:
    return reverse("place_tags" if isinstance(holder, Place) else "item_tags", args=[holder.pk])


def put(request):
    """Finds the thing or place that a scanned code goes on."""
    code, query = tags.read(request.GET.get("code", ""))[: Tag.LONGEST], request.GET.get("q", "").strip()
    if not code:
        return redirect("scan")
    shelves, places = shelves_of(request.user), Places(request.user)
    items = Item.objects.filter(collection__in=list(shelves)).select_related("owner", "box")
    if query:
        items = matching(items, query, places, shelves.values()).order_by("sort_title", "pk")
    else:
        items = items.order_by("-added_at", "-pk")
    found = [item for item in shelve(items[: SHOWN * 5], shelves) if item.can_change(request.user)]
    places.tell(*found)
    copies.tell_whose(request.user, *found)
    words = query.lower().split()
    spots = [place for place in places if words and all(word in place.path.lower() for word in words)]
    context = {
        "code": code, "query": query, "found": found[:SHOWN], "more": len(found) > SHOWN, "spots": spots[:SHOWN],
    }  # fmt: skip
    return render(request, "tag_put.html", context)


@require_POST
def label_things(request):
    """Gives each of these things a code from here, and shows their labels."""
    did = tag_actions.label_all(request.user, numbers(request.POST.get("items", "").split(",")))
    if (left := len(did.thing) - labels.MOST) > 0:
        says = ngettext(
            "Only %(most)s labels fit at once. %(left)s thing is left out.",
            "Only %(most)s labels fit at once. %(left)s things are left out.",
            left,
        )
        messages.info(request, says % {"most": labels.MOST, "left": left})
    return redirect(f"{reverse('labels')}?things={','.join(str(thing.pk) for thing in did.beside)}")
