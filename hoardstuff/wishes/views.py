"""The pages of wish lists. Every one gets its list through open_list, open_own or _open_public, and what others mark
as a gift through gifts.py, which tells its owner nothing."""

from dataclasses import asdict
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff import lookup, popups, public_links, siteconfig
from hoardstuff.actions import Refused
from hoardstuff.asked import kept, number, page_of
from hoardstuff.inventory import copies, history, looking_up, looks
from hoardstuff.inventory.access import collections_of, shelves_of
from hoardstuff.inventory.models import ADDS
from hoardstuff.lists.forms import ListShareForm

from . import actions, gifts, keeping, stores
from .actions import open_list, open_own, wish_of
from .forms import LinkForm, WishForm, WishListForm
from .models import Wish, WishList

PER_PAGE = 60
IN_INDEX = 60
ANYTHING = "any"  # a search for whatever has a barcode, without a type


def _open_public(token: str) -> WishList:
    return public_links.opened(WishList.objects, token)


# ---- looking


def index(request):
    if request.method == "POST":
        found = keeping.named(request.user, request.POST.get("name", ""))
        if found is None:
            messages.error(request, _("Give the wish list a name."))
            return redirect("wishes")
        return redirect("wish_list", found.pk)
    known = WishList.objects.visible_to(request.user).select_related("owner")
    known = known.prefetch_related("memberships__user", "memberships__group")
    known = sorted(known, key=lambda one: (one.name.casefold(), one.pk))
    rows = {found.pk: [] for found in known}
    for wish in Wish.objects.filter(list__in=known, got_at=None).select_related("type").defer("note"):
        rows[wish.list_id].append(wish)
    for found in known:
        found.wall_style, found.total = looks.wall_style(found.wall), len(rows[found.pk])
        found.shown = rows[found.pk][:IN_INDEX]
        for wish in found.shown:
            wish.list = found
    context = {
        "yours": [found for found in known if found.owner_id == request.user.pk],
        "given": [found for found in known if found.owner_id != request.user.pk],
    }
    return render(request, "wishes.html", context)


def _list_page(request, found: WishList):
    mine = found.owner_id == request.user.pk and not found.public
    wishes = found.wishes.filter(got_at=None).select_related("type").prefetch_related("links")
    page = page_of(request, wishes, PER_PAGE)
    page.object_list = list(page.object_list)
    amazon_site = siteconfig.get("amazon_site")
    for wish in page.object_list:
        wish.list = found
        wish.amazon_page, wish.shops = stores.of_wish(wish, amazon_site)
    gifts.tell(found, request.user, page.object_list, request.session.get("gifts", []))
    context = {
        "list": found, "mine": mine, "page": page, "total": page.paginator.count,
        "wall_style": looks.wall_style(found.wall), "own_public": found.public and found.owner_id == request.user.pk,
        "marks": gifts.shows_to(found, request.user),
    }  # fmt: skip
    if mine:
        targets = [shelf for shelf in collections_of(request.user) if shelf.role_of(request.user) in ADDS]
        for wish in page.object_list:
            wish.targets = [shelf for shelf in targets if shelf.type_id == wish.type_id]
        context["got"] = list(found.wishes.exclude(got_at=None).order_by("-got_at", "-pk")[:200])
    return render(request, "wish_list.html", context)


def one(request, pk):
    return _list_page(request, open_list(request.user, pk))


@login_not_required
def public(request, token):
    return public_links.unlisted(_list_page(request, _open_public(token)))


def cover(request, pk, wish, name):
    return keeping.cover_of(wish_of(open_list(request.user, pk), wish), name)


@login_not_required
def public_cover(request, token, wish, name):
    return public_links.unlisted(keeping.cover_of(wish_of(_open_public(token), wish), name))


# ---- giving


def _give(request, found: WishList, pk: int):
    """Marks a thing as someone's gift, or takes that back."""
    wish, keys = wish_of(found, pk), request.session.get("gifts", [])
    try:
        if "undo" in request.POST:
            did = gifts.take_back(found, wish, request.user, keys)
        else:
            did = gifts.give(found, wish, request.user, name=request.POST.get("name", ""))
            if did.beside.key:
                request.session["gifts"] = [*keys, did.beside.key]
    except Refused as no:
        messages.error(request, no.says)
    else:
        if did:
            history.tell(request, did.says, did.done)
    return redirect(wish.href)


@require_POST
def gift(request, pk, wish):
    return _give(request, open_list(request.user, pk), wish)


@login_not_required
@require_POST
def public_gift(request, token, wish):
    return public_links.unlisted(_give(request, _open_public(token), wish))


# ---- what its owner can do with the list


def settings(request, pk):
    form = WishListForm(instance=open_own(request.user, pk))
    if request.method == "POST":
        try:
            did = actions.change(request.user, pk, lambda found: WishListForm(request.POST, instance=found))
        except Refused as no:
            form = no.form
        else:
            history.tell(request, did.says, did.done)
            return redirect("wish_list", pk)
    # A form that was refused has changed the list in memory, and the rest of the page shouldn't show that.
    found = open_own(request.user, pk)
    context = {
        "form": form, "list": found, "share": ListShareForm(found=found), "walls": looks.WALLS,
        **public_links.shown(request, found, "public_wishes"),
    }  # fmt: skip
    return render(request, "wish_list_form.html", context)


@require_POST
def sharing(request, pk):
    found = open_own(request.user, pk)
    if member := request.POST.get("member"):
        share = get_object_or_404(found.memberships, pk=number(member))
        share.delete()
        messages.success(
            request, _("%(group)s can't see this wish list any more.") % {"group": share.group or share.user}
        )
    else:
        form = ListShareForm(request.POST, found=found)
        if form.is_valid():
            messages.success(request, _("%(who)s can see this wish list now.") % {"who": form.save(found)})
        else:
            messages.error(request, _("Choose who to share with."))
    return redirect("wish_list_settings", pk)


@require_POST
def public_link(request, pk):
    found = open_own(request.user, pk)
    public_links.change(request, found)
    return redirect("wish_list_settings", pk)


@require_POST
def delete(request, pk):
    messages.success(request, actions.delete(request.user, pk).says)
    return redirect("wishes")


# ---- what is on it


STARTS = ("title", "maker", "year", "identifier", "type")  # what a link to the form can fill in


def start(request):
    """The form for a new thing from anywhere in the app, once it is clear which list it is for."""
    given = urlencode({key: request.GET[key][:300] for key in STARTS if request.GET.get(key)})
    if request.method == "POST":
        if found := keeping.named(request.user, request.POST.get("name", "")):
            return popups.onward(redirect(f"{reverse('wish_new', args=[found.pk])}?{given}"))
        messages.error(request, _("Give the wish list a name."))
    lists = sorted(WishList.objects.filter(owner=request.user), key=lambda one: one.name.casefold())
    if len(lists) == 1 and request.method == "GET":
        return redirect(f"{reverse('wish_new', args=[lists[0].pk])}?{given}")
    return render(request, "wish_start.html", {"lists": lists, "given": given, "title": request.GET.get("title", "")})


@looking_up.may_scan
def add(request, pk):
    """Finding something to add: by barcode or name, by a link to a shop, or by hand."""
    found = open_own(request.user, pk)
    kinds = [kind for kind in actions.types_for(request.user) if not kind.by_hand]
    asked = request.POST.get("type") or request.GET.get("type") or request.session.get("wishing-for", "")
    kind = next((kind for kind in kinds if kind.slug == asked), None)
    if not kind and asked != ANYTHING:
        kind = kinds[0] if kinds else None
    if request.method == "POST":
        if "candidate" in request.POST:
            did = actions.add_found(request.user, pk, kind, looking_up.picked(request))
            history.tell(request, did.says, did.done)
            return redirect(f"{reverse('wish_add', args=[pk])}?{urlencode({'type': kind.slug if kind else ANYTHING})}")
        return _add_link(request, found)
    looks_for = kind.lookup if kind else "barcode"
    words, result = looking_up.answer(request.GET, looks_for)
    if "type" in request.GET:
        request.session["wishing-for"] = kind.slug if kind else ANYTHING
    if result:
        copies.find_anywhere(request.user, shelves_of(request.user), looking_up.all_of(result))
        for one in result.candidates:
            one.look = Wish(type=kind, title=one.called, maker=one.maker, found=asdict(one)).look
    by_name = looks_for in lookup.ASKS
    by_hand = {"title": words.text, "type": kind.slug if kind else ""}
    if result and result.identifier:
        by_hand = {"identifier": result.identifier, "type": by_hand["type"]}
    context = {
        "list": found, "kinds": kinds, "kind": kind, "words": words, "result": result, "kept": kept(request, "page"),
        "by_name": by_name, "wall_style": looks.wall_style(found.wall), "link": LinkForm(),
        "shape": kind.shape if kind else "box",
        "by_hand": urlencode({key: value for key, value in by_hand.items() if value}),
    }  # fmt: skip
    return render(request, "wish_add_popup.html" if popups.asked(request) else "wish_add.html", context)


def _add_link(request, found: WishList):
    form = LinkForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("Give the whole address of a page, starting with https://."))
        return redirect("wish_add", found.pk)
    url = form.cleaned_data["url"]
    try:
        did = actions.add_from_shop(request.user, found.pk, keeping.look_at(url))
    except Refused as no:
        messages.error(request, no.says)
        return redirect(f"{reverse('wish_new', args=[found.pk])}?{urlencode({'url': url})}")
    history.tell(request, did.says, did.done)
    return redirect("wish_edit", found.pk, did.thing.pk)


def edit(request, pk, wish=None):
    """The full form, for a new thing or one that is there."""
    found = open_own(request.user, pk)
    thing = wish_of(found, wish) if wish else Wish(list=found)

    def fill(one, kinds) -> WishForm:
        given = (request.POST, request.FILES) if request.method == "POST" else ()
        return WishForm(*given, instance=one, kinds=kinds, initial={} if wish else _started(request, kinds))

    if request.method == "POST":
        try:
            if wish:
                did = actions.edit(request.user, pk, wish, fill, clear="cover_clear" in request.POST)
            else:
                did = actions.add(request.user, pk, fill)
        except Refused as no:
            form = no.form
        else:
            history.tell(request, did.says, did.done)
            return redirect("wish_list", pk)
    else:
        form = fill(thing, actions.types_for(request.user))
    context = {"form": form, "list": found, "wish": thing if wish else None, "title": thing.title, "link": LinkForm()}
    return render(request, "wish_form.html", context)


def _started(request, kinds) -> dict:
    """What a link to the form fills in."""
    start = {name: request.GET.get(name, "")[:300] for name in ("title", "maker", "year", "identifier")}
    start["type"] = next((kind for kind in kinds if kind.slug == request.GET.get("type")), None)
    return start | {"url": request.GET.get("url", "")[:1000]}


@require_POST
def links(request, pk, wish):
    """Adds a link to a shop, asks one for its price again, or takes one away."""
    user, form = request.user, None
    if chosen := number(request.POST.get("remove") or request.POST.get("again")):
        work = actions.remove_link if "remove" in request.POST else actions.ask_price
    else:
        wish_of(open_own(user, pk), wish)  # before a shop is asked for anything
        form = LinkForm(request.POST)
    try:
        if form is None:
            did = work(user, pk, wish, chosen)
        elif form.is_valid():
            shown = keeping.look_at(form.cleaned_data["url"], form.cleaned_data["price"])
            did = actions.add_link(user, pk, wish, shown)
        else:
            raise Refused(_("Give the whole address of a page, starting with https://, and a price as a number."))
    except Refused as no:
        messages.error(request, no.says)
    else:
        history.tell(request, did.says, did.done)
    return redirect("wish_edit", pk, wish)


@require_POST
def got(request, pk, wish):
    """Takes a thing off the list because they have it now, and puts it in a collection if they want."""
    if "undo" in request.POST:
        did = actions.not_got(request.user, pk, wish)
    else:
        to = request.POST.get("to")
        did = actions.got(request.user, pk, wish, number(to) if to else None)
    history.tell(request, did.says, did.done)
    return redirect("item", did.beside.pk) if did.beside else redirect("wish_list", pk)


@require_POST
def wish_delete(request, pk, wish):
    did = actions.remove(request.user, pk, wish)
    history.tell(request, did.says, did.done)
    return redirect("wish_list", pk)
