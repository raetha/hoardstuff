"""The pages of lists. Every one gets its list through _open or _open_public, and its things through Showing."""

import copy
import secrets

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext
from django.views.decorators.http import require_POST

from hoardstuff import lookup, siteconfig
from hoardstuff.inventory import boxes, columns, looks, private
from hoardstuff.inventory.finding_views import Found
from hoardstuff.inventory.models import HERE, CollectionType, Item
from hoardstuff.inventory.places import Places
from hoardstuff.inventory.views import PER_PAGE, _cover, _matching, _open_item, _seen_in_public, _unlisted

from .forms import ListForm, ListShareForm
from .keeping import Lists, favorites_of, put
from .models import ListEntry, ThingList
from .showing import Showing, shelves_of

VIEWS = {"shelf": gettext_lazy("Shelf"), "covers": gettext_lazy("Covers"), "list": gettext_lazy("List")}
SORTS = {
    "title": (gettext_lazy("title"), ["sort_title", "pk"]),
    "maker": (gettext_lazy("who made it"), ["maker", "year", "sort_title", "pk"]),
    "year": (gettext_lazy("year"), ["year", "sort_title", "pk"]),
    "new": (gettext_lazy("last added"), ["-list_entries__added_at", "-list_entries__pk"]),
}
IN_INDEX = 60  # things to show of each list
ON_ITEM = 200  # names to offer


def _open(user, pk: int) -> ThingList:
    """The list, if *user* made it or was given it. Others are told it doesn't exist."""
    lists = ThingList.objects.visible_to(user).select_related("owner").prefetch_related("memberships__user")
    return get_object_or_404(lists.prefetch_related("memberships__group__people__user"), pk=pk)


def _open_own(user, pk: int) -> ThingList:
    found = _open(user, pk)
    if found.owner_id != user.pk:
        raise PermissionDenied
    return found


def _open_public(token: str) -> ThingList:
    if not siteconfig.enabled("public_links"):
        raise Http404
    found = get_object_or_404(
        ThingList.objects.filter(owner__is_active=True).select_related("owner"), public_token=token
    )
    found.public = True
    return found


def lists(request):
    """Everything this person made, and what others showed them."""
    if request.method == "POST":
        found = Lists(request.user).named(request.POST.get("name", ""))
        if found is None:
            messages.error(request, _("Give the list a name."))
            return redirect("lists")
        return redirect("list", found.pk)
    known = ThingList.objects.visible_to(request.user).select_related("owner").prefetch_related("memberships__user")
    known = sorted(
        known.prefetch_related("memberships__group"), key=lambda one: (not one.favorites, one.name.casefold(), one.pk)
    )
    mine = shelves_of(request.user)
    shelves = {request.user.pk: mine}
    for found in known:
        if found.owner_id not in shelves:
            shelves[found.owner_id] = shelves_of(found.owner)
    showing = {found.pk: Showing(found, request.user, theirs=mine, owners=shelves[found.owner_id]) for found in known}
    rows: dict[int, list[int]] = {found.pk: [] for found in known}
    own = Q(
        list__owner=request.user, item__collection__in=list(mine), **{f"item__{name}": v for name, v in HERE.items()}
    )
    for number, item in (
        ListEntry.objects.filter(own).order_by("item__sort_title", "item_id").values_list("list", "item")
    ):
        rows[number].append(item)
    for found in known:
        if found.owner_id != request.user.pk:
            rows[found.pk] = list(showing[found.pk].items.order_by("sort_title", "pk").values_list("pk", flat=True))
    shown = Item.objects.defer("search_text", "private_text", "synced", "notes").in_bulk(
        {pk for row in rows.values() for pk in row[:IN_INDEX]}
    )
    for found in known:
        found.total, found.wall_style = len(rows[found.pk]), looks.wall_style(found.wall)
        # Its own copy for each list, since what a thing leads to can differ between them.
        found.shown = [copy.copy(shown[pk]) for pk in rows[found.pk][:IN_INDEX] if pk in shown]
        showing[found.pk].ready(*found.shown)
    boxes.tell(*(item for found in known for item in found.shown))
    context = {
        "yours": [found for found in known if found.owner_id == request.user.pk],
        "given": [found for found in known if found.owner_id != request.user.pk],
    }
    return render(request, "lists.html", context)


def one(request, pk):
    found = _open(request.user, pk)
    return _list_page(request, Showing(found, request.user))


def _list_page(request, showing: Showing):
    found = showing.list
    view = request.GET.get("view") or (not found.public and request.session.get("view"))
    view = view if view in VIEWS else "shelf"
    if not found.public and request.GET.get("view") == view:
        request.session["view"] = view
    sort = request.GET.get("sort", "title")
    sort = sort if sort in SORTS else "title"
    query, only = request.GET.get("q", "").strip(), request.GET.get("type", "")

    everything = showing.items
    kinds = CollectionType.objects.filter(pk__in=everything.order_by().values("collection__type")).order_by("name")
    kinds = list(kinds)
    items = everything
    if showing.mine:
        items = _matching(items, query, Places(request.user), showing.theirs.values())
    else:  # some of it may only be known to its owner, so search finds things by what everyone sees
        items = _seen_in_public(items, query)
    if only in {kind.slug for kind in kinds}:
        items = items.filter(collection__type__slug=only)
    else:
        only = ""
    page = Paginator(items.order_by(*SORTS[sort][1]), PER_PAGE).get_page(request.GET.get("page"))
    showing.ready(*page)
    boxes.tell(*page)
    table = {}
    if view == "list":
        # Things of one type have their own columns. With several, there is only room for what they all have.
        one = next((kind for kind in kinds if kind.slug == only or len(kinds) == 1), None)
        table = {"mixed": not one, "headings": columns.headings(request, one.maker_label if one else "", sort)}
        if one:
            private.withhold(showing.viewer, *(item for item in page if not item.door))
            table["columns"] = columns.fill(page)
    kept = request.GET.copy()
    kept.pop("page", None)
    kept.pop("view", None)
    context = {
        "list": found, "mine": showing.mine, "page": page, "total": everything.count(), "view": view, "views": VIEWS,
        "wall_style": looks.wall_style(found.wall), "kinds": kinds if len(kinds) > 1 else [], "only": only,
        "sort": sort, "sorts": [(key, label) for key, (label, _) in SORTS.items()], "query": query,
        "kept": kept.urlencode(), **table,
    }  # fmt: skip
    return render(request, "list.html", context)


def _thing(showing: Showing, item: int) -> Item:
    if (thing := showing.get(item)) is None:
        raise Http404
    return thing


def _thing_page(request, showing: Showing, thing: Item):
    context = {
        "item": thing, "shelf": thing.collection, "wall_style": looks.wall_style(showing.list.wall),
        "source_name": lookup.source_name(thing.source), "credit": lookup.credit(thing.source), "facts": thing.details,
    }  # fmt: skip
    return render(request, "item.html", context)


def list_item(request, pk, item):
    """A thing that this person only sees because it is in a list. The others have their own page."""
    showing = Showing(_open(request.user, pk), request.user)
    thing = _thing(showing, item)
    return _thing_page(request, showing, thing) if thing.door else redirect("item", item)


def list_cover(request, pk, item, name):
    return _cover(_thing(Showing(_open(request.user, pk), request.user), item), name)


@login_not_required
def public_list(request, token):
    return _unlisted(_list_page(request, Showing(_open_public(token))))


@login_not_required
def public_list_item(request, token, item):
    showing = Showing(_open_public(token))
    return _unlisted(_thing_page(request, showing, _thing(showing, item)))


@login_not_required
def public_list_cover(request, token, item, name):
    return _unlisted(_cover(_thing(Showing(_open_public(token)), item), name))


# ---- what its owner can do


def list_settings(request, pk):
    found = _open_own(request.user, pk)
    form = ListForm(request.POST or None, instance=found)
    if form.is_valid():
        form.save()
        messages.success(request, _("Saved."))
        return redirect("list", pk)
    link = found.public_token and request.build_absolute_uri(reverse("public_list", args=[found.public_token]))
    context = {
        "form": form, "list": ThingList.objects.get(pk=pk), "share": ListShareForm(found=found), "walls": looks.WALLS,
        "public_allowed": siteconfig.enabled("public_links"), "public_link": link,
        "kept_back": Showing(found, request.user).kept_back,
    }  # fmt: skip
    return render(request, "list_form.html", context)


@require_POST
def list_sharing(request, pk):
    found = _open_own(request.user, pk)
    if member := request.POST.get("member"):
        share = get_object_or_404(found.memberships, pk=member if member.isdecimal() else 0)
        share.delete()
        messages.success(request, _("%(group)s can't see this list any more.") % {"group": share.group or share.user})
    else:
        form = ListShareForm(request.POST, found=found)
        if form.is_valid():
            messages.success(request, _("%(who)s can see this list now.") % {"who": form.save(found)})
        else:
            messages.error(request, _("Choose who to share with."))
    return redirect("list_settings", pk)


@require_POST
def list_public(request, pk):
    """Makes a public link, or stops it for good: the next one is different."""
    found = _open_own(request.user, pk)
    make = "stop" not in request.POST
    if make and not siteconfig.enabled("public_links"):
        raise PermissionDenied
    found.public_token = secrets.token_urlsafe(24) if make else ""
    found.save(update_fields=["public_token"])
    messages.success(
        request, _("Anyone with the link can look now.") if make else _("The public link has stopped working.")
    )
    return redirect("list_settings", pk)


@require_POST
def list_delete(request, pk):
    found = _open_own(request.user, pk)
    found.delete()
    messages.success(
        request, _("%(list)s deleted. The things that were in it are still in their collections.") % {"list": found}
    )
    return redirect("lists")


# ---- putting things in


def of_item(user, item: Item) -> dict:
    """What a thing's page shows of the lists of whoever looks at it."""
    own = sorted(ThingList.objects.filter(owner=user), key=lambda found: found.name.casefold())
    there = set(ListEntry.objects.filter(item=item, list__owner=user).values_list("list_id", flat=True))
    return {
        "favorite": any(found.favorites and found.pk in there for found in own),
        "on_lists": [found for found in own if found.pk in there and not found.favorites],
        "other_lists": [found for found in own if found.pk not in there and not found.favorites][:ON_ITEM],
    }


def _seen_by(found: ThingList) -> str:
    """Says who else sees what was just added, since a list may have been shared long ago."""
    who = [str(one) for one in found.shared_with]
    if found.public_token and siteconfig.enabled("public_links"):
        who.append(_("anyone with its public link"))
    return " " + _("It is shared with %(who)s.") % {"who": ", ".join(who)} if who else ""


@require_POST
def item_lists(request, pk):
    """Puts a thing in one of this person's lists, or takes it out. Anyone who sees a thing may: it changes
    nothing for others."""
    thing = _open_item(request.user, pk)
    out = request.POST.get("out", "")
    if out:
        own = ThingList.objects.filter(owner=request.user)
        found = favorites_of(request.user) if out == "favorite" else None
        found = found or get_object_or_404(own, pk=out if out.isdecimal() else 0)
        found.entries.filter(item=thing).delete()
        messages.success(request, _("%(title)s is out of %(list)s.") % {"title": thing.title, "list": found})
        return redirect("list", found.pk) if "from_list" in request.POST else redirect("item", pk)
    favorite = "favorite" in request.POST
    found = favorites_of(request.user) if favorite else Lists(request.user).named(request.POST.get("name", ""))
    if found is None:
        messages.error(request, _("Choose a list, or type a name for a new one."))
    else:
        put(found, [thing.pk])
        messages.success(
            request,
            _("%(title)s is in %(list)s.") % {"title": thing.title, "list": found} + _seen_by(found),
        )
    return redirect("item", pk)


@require_POST
def search_to_list(request):
    """Puts everything that a search finds in a list. What the search finds later isn't added by itself."""
    asked = QueryDict(request.POST.get("asked", ""))
    back = f"{reverse('search')}?{asked.urlencode()}"
    found = Lists(request.user).named(request.POST.get("name", ""))
    if found is None:
        messages.error(request, _("Give the list a name."))
        return redirect(back)
    items = [item.pk for item in Found(request.user, asked).items]
    new = put(found, items)
    messages.success(
        request,
        ngettext("%(new)s thing added to %(list)s.", "%(new)s things added to %(list)s.", new)
        % {"new": new, "list": found}
        + _seen_by(found),
    )
    return redirect("list", found.pk)
