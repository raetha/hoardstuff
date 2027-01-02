"""Adding things: looking them up, checking what was found, or typing it."""

from datetime import timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from hoardstuff import asked, lookup, popups
from hoardstuff.actions import Refused
from hoardstuff.asked import number
from hoardstuff.bundles import adding as into_bundle
from hoardstuff.bundles import showing as bundled
from hoardstuff.scans.models import Scan

from . import (
    actions,
    art_views,
    boxes,
    copies,
    copy_actions,
    covers,
    details,
    history,
    identifiers,
    looking_up,
    looks,
    tags,
)
from . import photo_views as photos
from .access import open_collection, open_item, open_to_change, owners_for, shelves_of
from .forms import ItemForm
from .models import ADDS, Item
from .places import Places
from .wording import said


def adding_for(request, shelf):
    """Whose things this person is adding to a shared collection. Remembered while they work through a pile."""
    key = f"adding-for-{shelf.pk}"
    if "whose" in request.GET:
        request.session[key] = request.GET["whose"]
    if len(shelf.people) == 1:
        return None
    offered = {str(person.pk) if person else "": person for person in owners_for(shelf, request.user)}
    return offered.get(request.session.get(key), None if shelf.joint else request.user)


def _adding_to(request, shelf, places: Places):
    """Where the things this person is adding go. Remembered like adding_for."""
    key = f"adding-to-{shelf.pk}"
    if "where" in request.GET:
        request.session[key] = request.GET["where"]
    return places.get(request.session.get(key))


def _box(request, shelf) -> Item | None:
    """The box set this person is filling, if they are."""
    wanted = request.POST.get("box") or request.GET.get("box", "")
    if not wanted:
        return None
    box = get_object_or_404(shelf.items.filter(box=None), pk=asked.number(wanted))
    box.collection = shelf
    if not box.can_change(request.user):
        raise PermissionDenied
    return box


def _find_again(pk: int, box: Item | None):
    """Back to where things are added, still to the same box."""
    page = reverse("item_find", args=[pk])
    return redirect(f"{page}?box={box.pk}" if box else page)


@looking_up.may_scan
def item_find(request, pk):
    shelf = open_collection(request.user, pk, *ADDS)
    if "tag" in request.GET:
        tags.wait(request, request.GET["tag"])
    if shelf.type.by_hand:
        return redirect("item_new", pk)
    box = _box(request, shelf)
    can_fill = [] if box else into_bundle.open_to(shelf, request.user)
    into = into_bundle.filling(request, shelf, can_fill)
    words, result = looking_up.answer(request.GET, shelf.type.lookup)
    # A barcode nothing was found for stays with the thing when it is then found by name.
    code = identifiers.parse(request.GET.get("code", ""))
    if result:
        for found in result.candidates if code else []:
            found.identifier = found.identifier or code
        others = shelves_of(request.user, type=shelf.type_id)
        whose = box.belongs_to if box else adding_for(request, shelf)
        copies.find(request.user, shelf, others, looking_up.all_of(result), whose)
        if into:
            bundled.tell_found(into, shelf, request.user, looking_up.all_of(result))
        if result.pictured:
            looking_up.own_first(result)
        for found in result.candidates:
            found.look = looks.of(Item(collection=shelf, title=found.title, maker=found.maker, data=found.data))
    asks = lookup.ASKS.get(shelf.type.lookup, {})
    context = {
        "shelf": shelf, "words": words, "result": result, "code": code, "wall_style": looks.wall_style(shelf.wall),
        "asks": [(name, said(label, shelf.type), getattr(words, name) or "") for name, label in asks.items()],
        "narrowed": any(getattr(words, name) for name in asks), "box": box, "tag": tags.waiting(request),
        "how_many": not box and shelf.type.has.in_piles,
        "can_fill": can_fill, "into": into and bundled.counted(request, into),
        "to_into": f"?into={into.pk}" if into else "",
    }  # fmt: skip
    if result:
        context["kept"], context["elsewhere"] = asked.kept(request, "page"), asked.kept(request, "page", "from")
        by_hand = {"identifier": result.identifier or code, "title": words.title or words.text, "maker": words.maker}
        if result.identifier:
            by_hand.pop("title")
        elif result.of:
            by_hand |= {"title": result.of.title, "maker": result.of.maker}
        by_hand["box"], by_hand["into"] = box and box.pk, into and into.pk
        if result.identifier and not box and looking_up.belongs_elsewhere(result, shelf.type, shelves_of(request.user)):
            # Scanned into the wrong collection. The scanner that takes anything knows the right one.
            context["elsewhere_href"] = f"{reverse('scan_add')}?{urlencode({'q': result.identifier})}"
        context["by_hand"] = urlencode({key: value for key, value in by_hand.items() if value})
    owners = owners_for(shelf, request.user) if not box else []
    context |= {"whose": adding_for(request, shelf), "owners": owners if len(owners) > 1 < len(shelf.people) else []}
    places = Places(request.user)
    context |= {"where": _adding_to(request, shelf, places), "places": [] if box else places}
    if request.headers.get("X-Fragment"):
        return render(request, "_results.html", context)
    # Choosing whose they are or where they go keeps the results.
    typed = {"q": words.text} | request.GET.dict()
    context["searched"] = [(key, value) for key, value in typed.items() if key not in ("whose", "where", "into", "tag")]
    if popups.asked(request):
        return render(request, "item_find_popup.html", context)
    recent = shelf.items.filter(added_by=request.user, added_at__gte=timezone.now() - timedelta(hours=12))
    if box:
        recent = box.contents.all()
    context["recent"] = list(recent.order_by("-added_at", "-pk")[:12])
    for item in context["recent"]:
        item.collection = shelf
    boxes.tell(*context["recent"])
    return render(request, "item_find.html", context)


@require_POST
def item_quick_add(request, pk):
    """Puts it on the shelf with what the search said, and fetches the rest when that is done."""
    shelf = open_collection(request.user, pk, *ADDS)
    box, found = _box(request, shelf), looking_up.picked(request)
    finish = request.POST.get("finish", "")
    if finish not in found.finishes:
        finish = ""
    whose, there = adding_for(request, shelf), None
    if found.finishes and not box and "apart" not in request.POST:
        there = copies.in_finish(request.user, shelf, found, finish, whose)
    did = actions.add_found(
        request.user, shelf, found, whose=whose, place=_adding_to(request, shelf, Places(request.user)), box=box,
        finish=finish, many=asked.how_many(request.POST.get("copies"), copies.MOST), there=there,
        photo=photos.scanned(request, shelf), tag=tags.waiting(request),
    )  # fmt: skip
    if not did.beside.counted:
        tags.wait(request, "")
    return tell_added(request, did, _find_again(pk, box))


def tell_added(request, did, after):
    """Says what was added, in a popup or on the page *after* this, and puts it in the deck that is being filled."""
    for says in did.but:
        messages.error(request, says)
    into = None
    for item, many in did.beside.piles:
        into = into_bundle.put_new(request, item, many) or into
    history.tell(request, did.says, did.done)
    context = {
        "item": did.thing, "many": sum(many for _item, many in did.beside.piles), "counted": did.beside.counted,
        "into": into, "undo": history.button(did.done),
    }  # fmt: skip
    return popups.says(after, "_added.html", context)


@require_POST
def item_one_more(request, pk):
    """Counts one more copy that is just like this one, or as many as it says."""
    photo = photos.scanned(request, open_to_change(request.user, pk).collection)
    did = copy_actions.one_more(
        request.user, pk, asked.how_many(request.POST.get("copies"), copies.MOST), photo=photo
    )  # fmt: skip
    adding = {"adding", "candidate"} & set(request.POST)
    after = redirect("item_find", did.thing.collection_id) if adding else redirect("item", did.thing.pk)
    return tell_added(request, did, after)


def _begin(request, shelf, box: Item | None, places: Places) -> Item:
    """A new thing, where and for whom this person is adding things now."""
    if box:
        return boxes.start(box, by=request.user)
    item = Item(collection=shelf, added_by=request.user, owner=adding_for(request, shelf))
    item.place = _adding_to(request, shelf, places)
    return item


def _start_like(item, other) -> None:
    """Begins another edition with what every edition shares."""
    if other.collection.type_id != item.collection.type_id:
        return
    shared = ["title", "maker", "series", "series_number"]
    shared += [f"data.{field['key']}" for field in item.collection.type.fields if field.get("work")]
    for path in shared:
        details.write(item, path, details.read(other, path))


def item_new(request, pk):
    """The full form: empty, or filled in from a result to check before saving."""
    shelf = open_collection(request.user, pk, *ADDS)
    if "tag" in request.GET:
        tags.wait(request, request.GET["tag"])
    places, box = Places(request.user), _box(request, shelf)
    item = _begin(request, shelf, box, places)
    found, picked = None, ""
    waits = number(request.POST.get("scan") or request.GET.get("scan"))  # a photo from the scanner, or a barcode
    scan = Scan.objects.filter(pk=waits, person=request.user).first() if waits else None
    if request.POST.get("candidate"):
        chosen = looking_up.picked(request)
        picked, found = chosen.signed, lookup.enrich(chosen)
        details.take(item, found)
    copy_of = request.POST.get("copy_of") or request.GET.get("copy_of", "")
    copied = open_item(request.user, number(copy_of)) if copy_of.isdecimal() and not found else None
    if copied:
        copies.start_like(item, copied, by=request.user)
    saving = request.method == "POST" and "save" in request.POST
    if not saving and not found and not copied:
        item.identifier = identifiers.parse(request.GET.get("identifier", "")) or ""
        for path, longest in (("title", 300), ("maker", 300), ("series", 200), ("series_number", 20)):
            setattr(item, path, request.GET.get(path, "")[:longest])
        item.year = asked.number(request.GET.get("year", "")) or None
        for field in shelf.type.fields:  # such as the mint mark, from an empty place in a coin book
            if field["kind"] in ("text", "choice") and (given := request.GET.get(f"data.{field['key']}")):
                item.data[field["key"]] = given[:200]
        if request.GET.get("like", "").isdecimal():
            _start_like(item, open_item(request.user, number(request.GET["like"])))
    owners = owners_for(shelf, request.user)
    given = (request.POST, request.FILES) if saving else ()
    form = ItemForm(*given, instance=item, shelf=shelf, seen=places, owners=owners)
    if saving:
        try:
            did = actions.add(
                request.user, form, box=box, found=found, like=copied, photo=photos.scanned(request, shelf),
                cover=scan and scan.photo and covers.opened_as(scan.photo), tag=tags.waiting(request),
            )  # fmt: skip
        except Refused:
            pass
        else:
            return _added(request, shelf, did, box, scan)
    context = {"form": form, "shelf": shelf, "found": found, "candidate": picked, "box": box}
    context["tag"], context["scan"] = tags.waiting(request), scan
    context["copied"], context["into"] = copied, None if box else into_bundle.named(request, shelf)
    return render(request, "item_form.html", context)


def _added(request, shelf, did, box: Item | None, scan: Scan | None):
    """Where to go once the full form is saved, and what it says there."""
    item = did.thing
    tags.wait(request, "")
    for says in did.but:
        messages.error(request, says)
    into = into_bundle.put_new(request, item, item.copies)
    if scan:
        scan.delete()
    if "another" in request.POST and not box:
        request.session[f"adding-for-{shelf.pk}"] = str(item.owner_id or "")
        request.session[f"adding-to-{shelf.pk}"] = str(item.place_id or "")
    history.tell(request, did.says, did.done)
    if did.beside and "another" not in request.POST and art_views.is_next(item):
        return redirect("art_cut", item.pk, did.beside.pk)
    after = _find_again(shelf.pk, box) if "another" in request.POST else redirect("item", item.pk)
    context = {"item": item, "many": 1 if box else item.copies, "into": into, "undo": history.button(did.done)}
    return popups.says(after, "_added.html", context)
