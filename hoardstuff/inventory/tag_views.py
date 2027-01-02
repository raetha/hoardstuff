"""The pages for putting codes on things and places. tags.py has the rules."""

from contextlib import contextmanager

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from hoardstuff.asked import number, numbers

from . import copies, history, labels, several, tags
from .access import open_to_change, shelve, shelves_of
from .looking_up import may_scan
from .models import Action, Item, Place, Tag
from .place_actions import open_place
from .places import Places
from .searching import matching

SHOWN = 40


@may_scan
def item_tags(request, pk):
    """The codes on a thing, and another one for it."""
    thing = open_to_change(request.user, pk)
    return _page(request, thing, reverse("item", args=[pk]))


@may_scan
def place_tags(request, pk):
    here = open_place(request.user, pk)[1]
    return _page(request, here, reverse("place", args=[pk]))


def _page(request, holder, back: str):
    asked, taken, problem = request.POST, None, ""
    code = tags.read(asked.get("code", "") or request.GET.get("code", ""))
    if request.method == "POST":
        if "remove" in asked:
            gone = get_object_or_404(holder.tags, pk=number(asked["remove"]))
            with _changing(request, holder) as done:
                gone.delete()
            history.tell(request, _("%(code)s is off now.") % {"code": gone}, done)
            return redirect(_tags_of(holder))
        try:
            with _changing(request, holder) as done:
                holder = _which(request, holder)
                if "make" in asked:
                    tags.label_of(holder)
                    says = _("It has a code now.")
                else:
                    code = tags.put_on(request.user, holder, code, instead="instead" in asked)
                    says = _("%(code)s is on %(called)s now.") % {"code": code, "called": tags.called(holder)}
        except tags.BadTag as exc:
            problem = str(exc)
            if isinstance(exc, tags.Taken) and tags.can_take_off(request.user, exc.by, code):
                taken = exc.by
        else:
            history.tell(request, says, done)
            if "make" in asked:
                return redirect(_tags_of(holder))
            return redirect("place", holder.pk) if isinstance(holder, Place) else redirect("item", holder.pk)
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


@contextmanager
def _changing(request, *holders):
    with history.doing(request.user, Action.Kind.TAGS) as done:
        history.watch_rows("tags", *(holder for holder in holders if isinstance(holder, Item)))
        done.beside.watch_places(*(holder for holder in holders if isinstance(holder, Place)))
        yield done


def _tags_of(holder) -> str:
    return reverse("place_tags" if isinstance(holder, Place) else "item_tags", args=[holder.pk])


def _which(request, holder):
    """What gets the code. A code names one copy, so of several that are counted together one is set apart for it,
    unless someone says that it is for all of them, such as for a bag of cards."""
    if isinstance(holder, Place) or request.POST.get("which") != "one":
        return holder
    return copies.set_apart(holder, by=request.user) or holder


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
    wanted = numbers(request.POST.get("items", "").split(","))
    things = [thing for thing in several.open_all(request.user, wanted) if thing.can_change(request.user)]
    if not things:
        raise PermissionDenied
    if (left := len(things) - labels.MOST) > 0:
        says = ngettext(
            "Only %(most)s labels fit at once. %(left)s thing is left out.",
            "Only %(most)s labels fit at once. %(left)s things are left out.",
            left,
        )
        messages.info(request, says % {"most": labels.MOST, "left": left})
    things = things[: labels.MOST]
    with _changing(request, *things):
        for thing in things:
            tags.label_of(thing)
    return redirect(f"{reverse('labels')}?things={','.join(str(thing.pk) for thing in things)}")
