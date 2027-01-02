"""Adding things: looking them up, checking what was found, or typing it."""

from datetime import timedelta
from urllib.parse import urlencode

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff import asked, lookup, popups
from hoardstuff.asked import number
from hoardstuff.bundles import adding as into_bundle
from hoardstuff.bundles import showing as bundled
from hoardstuff.importing import filling
from hoardstuff.scans import waiting
from hoardstuff.scans.models import Scan

from . import (
    additions,
    arrivals,
    art_views,
    boxes,
    copies,
    covers,
    details,
    history,
    identifiers,
    looking_up,
    looks,
    tags,
    values,
)
from . import photo_views as photos
from .access import open_collection, open_item, owners_for, shelves_of
from .forms import ItemForm
from .item_views import item_one_more
from .models import ADDS, Action, Item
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
    there, photo = None, photos.scanned(request, shelf)
    if found.finishes and not box and "apart" not in request.POST:
        there = copies.in_finish(request.user, shelf, found, finish, adding_for(request, shelf))
        if there and not photo:
            return item_one_more(request, there.pk)

    def new(many: int) -> Item:
        item = _begin(request, shelf, box, Places(request.user))
        arrivals.take_in(item, found, finish=finish, copies=item.copies if box else many)
        return item

    many = 1 if box else asked.how_many(request.POST.get("copies"), copies.MOST)
    with history.doing(request.user, Action.Kind.ADD, *([box] if box else [])) as done:
        # The one in the photo is a copy of its own. The rest are only counted, with those that are there already.
        made, rest = [new(1 if photo else many)], None
        if photo:
            photos.keep(made[0], photo, by=request.user, caption=_("The front"))
            if many > 1 and there:
                copies.count_more(there, many - 1)
                rest = there
            elif many > 1:
                rest = new(many - 1)
                made.append(rest)
        tags.take_waiting(request, made[0])
    into = into_bundle.put_new(request, made[0], made[0].copies)
    if rest:
        into = into_bundle.put_new(request, rest, many - 1) or into
    for item in made:
        filling.complete_soon(item, found, by=request.user)
        waiting.found_its_place(request.user, item)
    item = made[0]
    said = _("%(copies)s copies of %(called)s added.") if many > 1 else _("%(called)s added.")
    history.tell(request, said % {"copies": many, "called": item.called}, done)
    context = {"item": item, "many": many, "into": into, "undo": history.button(done)}
    return popups.says(_find_again(pk, box), "_added.html", context)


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
    before = details.snapshot(item)
    given = (request.POST, request.FILES) if saving else ()
    form = ItemForm(*given, instance=item, shelf=shelf, seen=places, owners=owners)
    if saving and form.is_valid():
        with history.doing(request.user, Action.Kind.ADD, *([box] if box else [])) as done:
            form.put()
            details.save(item, before, by=request.user)
            additions.find_listed(item)
            tags.take_waiting(request, item)
            if copied and not box:
                boxes.copy_contents(item, copied, by=request.user)
            if photo := photos.scanned(request, shelf):
                photos.keep(item, photo, by=request.user, caption=_("The front"))
        into = into_bundle.put_new(request, item, item.copies)
        if found:
            filling.complete_soon(item, found, by=request.user)
        elif copied and not form.cleaned_data["cover_file"]:
            copies.copy_cover(item, copied)
        if picture := form.cleaned_data["cover_file"] or scan and scan.photo and covers.opened_as(scan.photo):
            photo = covers.add(item, picture, by=request.user)
            covers.choose(item, photo)
            item.save()
        if scan:
            scan.delete()
        waiting.found_its_place(request.user, item)
        if not found:
            values.soon(item)
        if "another" in request.POST and not box:
            request.session[f"adding-for-{pk}"] = str(item.owner_id or "")
            request.session[f"adding-to-{pk}"] = str(item.place_id or "")
        history.tell(request, _("%(called)s added.") % {"called": item.called}, done)
        if picture and "another" not in request.POST and art_views.is_next(item):
            return redirect("art_cut", item.pk, photo.pk)
        after = _find_again(pk, box) if "another" in request.POST else redirect("item", item.pk)
        context = {"item": item, "many": 1 if box else item.copies, "into": into, "undo": history.button(done)}
        return popups.says(after, "_added.html", context)
    context = {"form": form, "shelf": shelf, "found": found, "candidate": picked, "box": box}
    context["tag"], context["scan"] = tags.waiting(request), scan
    context["copied"], context["into"] = copied, None if box else into_bundle.named(request, shelf)
    return render(request, "item_form.html", context)
