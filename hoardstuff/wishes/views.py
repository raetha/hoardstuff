"""The pages of wish lists. Every one gets its list through _open, _open_own or _open_public.

The list's owner must not find out what others mark as a gift, or that they did. So gifts are only read in _marks
and _give, which both turn the owner away, also from the public page."""

import secrets
from dataclasses import asdict
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff import lookup, popups, public_links, siteconfig
from hoardstuff.asked import kept, number, page_of
from hoardstuff.importing import filling
from hoardstuff.inventory import collecting, copies, history, looking_up, looks, values
from hoardstuff.inventory.access import collections_of, shelves_of
from hoardstuff.inventory.models import ADDS, Action, CollectionType
from hoardstuff.inventory.picture_views import send
from hoardstuff.lists.forms import ListShareForm
from hoardstuff.lists.keeping import seen_by, tidy

from . import keeping, prices, stores, undoing
from .forms import LinkForm, WishForm, WishListForm
from .models import Gift, Wish, WishList

PER_PAGE = 60
IN_INDEX = 60
ANYTHING = "any"  # a search for whatever has a barcode, without a type


def _open(user, pk: int) -> WishList:
    """The list, if *user* made it or was given it. Others are told it doesn't exist."""
    lists = WishList.objects.visible_to(user).select_related("owner")
    return get_object_or_404(lists.prefetch_related("memberships__user", "memberships__group"), pk=pk)


def _open_own(user, pk: int) -> WishList:
    found = _open(user, pk)
    if found.owner_id != user.pk:
        raise PermissionDenied
    return found


def _open_public(token: str) -> WishList:
    return public_links.opened(WishList.objects, token)


def _wish(found: WishList, pk: int) -> Wish:
    """A thing on a list. What its owner has got by now is gone for others."""
    wishes = found.wishes.select_related("type")
    wish = get_object_or_404(wishes, pk=pk)
    wish.list = found
    return wish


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


def _marks(request, found: WishList, wishes) -> None:
    """Says of each thing how many of it are taken, by whom, and whether by whoever looks. Never for its owner."""
    if found.owner_id == request.user.pk or not found.gifts:
        return
    marked = {}
    for gift in Gift.objects.filter(wish__in=wishes).select_related("person"):
        marked.setdefault(gift.wish_id, []).append(gift)
    mine = _is_mine(request)
    for wish in wishes:
        gifts = marked.get(wish.pk, [])
        wish.taken, wish.left = len(gifts), max(0, wish.count - len(gifts))
        wish.yours = sum(map(mine, gifts))
        names = [str(gift.person) if gift.person else gift.name for gift in gifts if not mine(gift)]
        wish.givers = ", ".join(dict.fromkeys(filter(None, names)))


def _is_mine(request):
    keys = request.session.get("gifts", [])
    person = request.user.pk
    return lambda gift: bool(person and gift.person_id == person or gift.key and gift.key in keys)


def _list_page(request, found: WishList):
    mine = found.owner_id == request.user.pk and not found.public
    wishes = found.wishes.filter(got_at=None).select_related("type").prefetch_related("links")
    page = page_of(request, wishes, PER_PAGE)
    page.object_list = list(page.object_list)
    amazon_site = siteconfig.get("amazon_site")
    for wish in page.object_list:
        wish.list = found
        wish.amazon_page, wish.shops = stores.of_wish(wish, amazon_site)
    _marks(request, found, page.object_list)
    context = {
        "list": found, "mine": mine, "page": page, "total": page.paginator.count,
        "wall_style": looks.wall_style(found.wall), "own_public": found.public and found.owner_id == request.user.pk,
        "marks": found.gifts and found.owner_id != request.user.pk,
    }  # fmt: skip
    if mine:
        targets = [shelf for shelf in collections_of(request.user) if shelf.role_of(request.user) in ADDS]
        for wish in page.object_list:
            wish.targets = [shelf for shelf in targets if shelf.type_id == wish.type_id]
        context["got"] = list(found.wishes.exclude(got_at=None).order_by("-got_at", "-pk")[:200])
    return render(request, "wish_list.html", context)


def one(request, pk):
    return _list_page(request, _open(request.user, pk))


@login_not_required
def public(request, token):
    return public_links.unlisted(_list_page(request, _open_public(token)))


def _cover(found: WishList, wish: int, name: str):
    thing = _wish(found, wish)
    stem = thing.cover.removesuffix(".jpg")
    sizes = {f"{stem}{size}.jpg": size for size in ("", "-m", "-s")} if stem else {}
    if name not in sizes:
        raise Http404
    return send(thing.cover, sizes[name])


def cover(request, pk, wish, name):
    return _cover(_open(request.user, pk), wish, name)


@login_not_required
def public_cover(request, token, wish, name):
    return public_links.unlisted(_cover(_open_public(token), wish, name))


# ---- giving


def _give(request, found: WishList, pk: int):
    """Marks a thing as someone's gift, or takes that back."""
    if found.owner_id == request.user.pk or not found.gifts:
        raise PermissionDenied
    wish = _wish(found, pk)
    back = redirect(wish.href)
    if "undo" in request.POST:
        mine = [gift for gift in wish.gifts.all() if _is_mine(request)(gift)]
        if mine:
            mine[-1].delete()
            messages.success(request, _("%(wish)s is free for someone else to give.") % {"wish": wish})
        return back
    with transaction.atomic():
        wish = Wish.objects.select_for_update().get(pk=wish.pk)  # so that two people can't both give the last one
        free = wish.got_at is None and wish.gifts.count() < wish.count
        if free:
            gift = Gift(wish=wish)
            if request.user.is_authenticated:
                gift.person = request.user
            else:
                gift.key, gift.name = secrets.token_hex(16), tidy(request.POST.get("name", ""))
                request.session["gifts"] = [*request.session.get("gifts", []), gift.key]
            gift.save()
    if free:
        messages.success(
            request,
            _("%(wish)s is marked as your gift. %(owner)s doesn't see that.") % {"wish": wish, "owner": found.owner},
        )
    else:
        messages.error(request, _("Someone was before you with %(wish)s.") % {"wish": wish})
    return back


@require_POST
def gift(request, pk, wish):
    return _give(request, _open(request.user, pk), wish)


@login_not_required
@require_POST
def public_gift(request, token, wish):
    return public_links.unlisted(_give(request, _open_public(token), wish))


# ---- what its owner can do with the list


def settings(request, pk):
    found = _open_own(request.user, pk)
    form = WishListForm(request.POST or None, instance=found)
    if form.is_valid():
        form.save()
        messages.success(request, _("Saved."))
        return redirect("wish_list", pk)
    context = {
        "form": form, "list": WishList.objects.get(pk=pk), "share": ListShareForm(found=found), "walls": looks.WALLS,
        **public_links.shown(request, found, "public_wishes"),
    }  # fmt: skip
    return render(request, "wish_list_form.html", context)


@require_POST
def sharing(request, pk):
    found = _open_own(request.user, pk)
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
    found = _open_own(request.user, pk)
    public_links.change(request, found)
    return redirect("wish_list_settings", pk)


@require_POST
def delete(request, pk):
    found = _open_own(request.user, pk)
    found.delete()
    messages.success(request, _("%(list)s deleted.") % {"list": found})
    return redirect("wishes")


# ---- what is on it


def _kinds(user) -> list[CollectionType]:
    """The types to offer: what someone collects first, then the others, since a wish can be the first."""
    mine = collecting.types_of(user)
    return mine + [kind for kind in collecting.offered_to(user) if kind not in mine]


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
    found = _open_own(request.user, pk)
    kinds = [kind for kind in _kinds(request.user) if not kind.by_hand]
    asked = request.POST.get("type") or request.GET.get("type") or request.session.get("wishing-for", "")
    kind = next((kind for kind in kinds if kind.slug == asked), None)
    if not kind and asked != ANYTHING:
        kind = kinds[0] if kinds else None
    if request.method == "POST":
        if "candidate" in request.POST:
            wish = keeping.from_lookup(found, kind, looking_up.picked(request))
            _tell_added(request, found, wish)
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


def _tell_added(request, found: WishList, wish: Wish) -> None:
    """After it was saved, since asking a shop or a source for it takes a while."""
    with history.doing(request.user, Action.Kind.WISHES) as done:
        done.beside.made_wish(wish)
    history.tell(request, _("%(wish)s is on %(list)s.") % {"wish": wish, "list": found} + seen_by(found), done)


def _add_link(request, found: WishList):
    form = LinkForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("Give the whole address of a page, starting with https://."))
        return redirect("wish_add", found.pk)
    wish = keeping.from_page(found, form.cleaned_data["url"])
    if wish is None:
        messages.error(
            request, _("That shop doesn't tell other programs what it sells. Fill it in, and the link stays.")
        )
        return redirect(
            f"{reverse('wish_new', args=[found.pk])}?{urlencode({'url': form.cleaned_data['url']})}"
        )  # fmt: skip
    _tell_added(request, found, wish)
    return redirect("wish_edit", found.pk, wish.pk)


def edit(request, pk, wish=None):
    """The full form, for a new thing or one that is there."""
    found = _open_own(request.user, pk)
    thing = _wish(found, wish) if wish else Wish(list=found)
    kinds = _kinds(request.user)
    start = {}
    if not wish:
        start = {name: request.GET.get(name, "")[:300] for name in ("title", "maker", "year", "identifier")}
        start["url"] = request.GET.get("url", "")[:1000]
        start["type"] = next((kind for kind in kinds if kind.slug == request.GET.get("type")), None)
    form = WishForm(request.POST or None, request.FILES or None, instance=thing, kinds=kinds, initial=start)
    if request.method == "POST" and form.is_valid():
        picture, url = form.cleaned_data["cover_file"], form.cleaned_data.get("url")
        shop = keeping.look_at(url, picture=not picture) if url else None
        with history.doing(request.user, Action.Kind.WISHES) as done:
            if wish:
                done.beside.watch_wishes(thing)
            thing = form.save(commit=False)
            if "type" in form.changed_data:
                thing.found, thing.ask_at = {}, None  # what a source said about another kind of thing
            if picture:
                thing.show(picture)
            elif "cover_clear" in request.POST:
                thing.show(None)
            thing.save()
            if shop:
                keeping.link(thing, *shop)
            if not wish:
                done.beside.made_wish(thing)
        history.tell(
            request,
            _("Saved.") if wish else _("%(thing)s is on %(list)s.") % {"thing": thing, "list": found} + seen_by(found),
            done,
        )
        return redirect("wish_list", pk)
    # A form that was refused has changed the thing in memory, and the page's heading shouldn't.
    title = Wish.objects.values_list("title", flat=True).get(pk=wish) if wish else ""
    context = {"form": form, "list": found, "wish": thing if wish else None, "title": title, "link": LinkForm()}
    return render(request, "wish_form.html", context)


@require_POST
def links(request, pk, wish):
    """Adds a link to a shop, asks one for its price again, or takes one away."""
    thing = _wish(_open_own(request.user, pk), wish)
    if chosen := request.POST.get("remove") or request.POST.get("again"):
        link = get_object_or_404(thing.links, pk=number(chosen))
        if "remove" in request.POST:
            with history.doing(request.user, Action.Kind.WISHES) as done:
                done.beside.watch_wishes(thing)
                link.delete()
            history.tell(request, _("The link to %(name)s is gone.") % {"name": link.name}, done)
        else:
            page = prices.look(link)
            link.save()
            if page and page.price is not None:
                messages.success(
                    request, _("%(name)s asks %(amount)s now.") % {"name": link.name, "amount": link.amount}
                )
            else:
                messages.error(request, _("%(name)s doesn't tell other programs its price.") % {"name": link.name})
        return redirect("wish_edit", pk, wish)
    form = LinkForm(request.POST)
    if form.is_valid():
        shop = keeping.look_at(form.cleaned_data["url"], form.cleaned_data["price"], picture=not thing.cover)
        with history.doing(request.user, Action.Kind.WISHES) as done:
            done.beside.watch_wishes(thing)
            keeping.link(thing, *shop)
        history.tell(request, _("The link to %(name)s is saved.") % {"name": shop[0].name}, done)
    else:
        messages.error(request, _("Give the whole address of a page, starting with https://, and a price as a number."))
    return redirect("wish_edit", pk, wish)


@require_POST
def got(request, pk, wish):
    """Takes a thing off the list because they have it now, and puts it in a collection if they want."""
    thing = _wish(_open_own(request.user, pk), wish)
    if "undo" in request.POST:
        with history.doing(request.user, Action.Kind.WISHES) as done:
            done.beside.watch_wishes(thing)
            Wish.objects.filter(pk=wish).update(got_at=None)
        history.tell(request, _("%(thing)s is on the list again.") % {"thing": thing}, done)
        return redirect("wish_list", pk)
    shelf = None
    if to := request.POST.get("to"):
        shelves = collections_of(request.user).filter(type=thing.type_id)
        shelf = get_object_or_404(shelves, pk=number(to))
        if shelf.role_of(request.user) not in ADDS:
            raise PermissionDenied
    with history.doing(request.user, Action.Kind.ADD if shelf else Action.Kind.WISHES) as done:
        done.beside.watch_wishes(thing)
        # Asked twice, it still becomes one thing.
        if not Wish.objects.filter(pk=wish, got_at=None).update(got_at=timezone.now()):
            return redirect("wish_list", pk)
        item = keeping.into(shelf, thing, request.user) if shelf else None
        if item:
            history.made(item)
    if item and thing.candidate and (thing.ask_at or thing.ask_tries):  # its picture hasn't come
        filling.complete_soon(item, thing.candidate, by=request.user)
    elif item:
        values.soon(item)
    history.tell(
        request,
        _("%(thing)s is in %(collection)s now.") % {"thing": thing, "collection": item.collection}
        if item
        else _("%(thing)s is off the list.") % {"thing": thing},
        done,
    )
    return redirect("item", item.pk) if item else redirect("wish_list", pk)


@require_POST
def wish_delete(request, pk, wish):
    thing = _wish(_open_own(request.user, pk), wish)
    with history.doing(request.user, Action.Kind.WISHES) as done:
        done.beside.watch_wishes(thing)
        undoing.drop(thing)
    history.tell(request, _("%(thing)s removed.") % {"thing": thing}, done)
    return redirect("wish_list", pk)
