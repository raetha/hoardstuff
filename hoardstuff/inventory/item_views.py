"""What can be done with one thing besides editing it: its source, its box, its copies, and its pictures."""

import json

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from hoardstuff import asked, lookup, popups
from hoardstuff.asked import number, numbers
from hoardstuff.bundles import adding as into_bundle
from hoardstuff.importing import filling
from hoardstuff.importing.models import Unfilled
from hoardstuff.together import Clash

from . import (
    additions,
    art_views,
    boxes,
    copies,
    covers,
    details,
    history,
    looks,
    photo_views,
    private,
    spines,
    values,
    whereabouts,
)
from .access import move_to, open_item, open_to_change, owners_for, targets_for
from .forms import CutForm, ItemForm, PictureForm
from .models import Action, Item
from .places import Places, put
from .refresh import refresh
from .searching import matching


def own_values(item) -> list[dict]:
    """Where someone's own value stands instead of what the source says."""
    known = {field.path: field for field in details.fields_of(item.collection)}
    found = [
        {"field": known[path], "mine": known[path].shown(details.read(item, path)), "theirs": known[path].shown(says)}
        for path, says in item.synced.items()
        if path in item.edited and path in known
    ]
    if "cover" in item.edited and covers.the_sources(item):
        found.append(
            {"field": details.COVER, "mine": _("your own") if item.cover else _("none"), "theirs": _("their picture")}
        )
    return found


@require_POST
def item_go_back(request, pk):
    """Drops someone's own values for the source's."""
    thing = open_to_change(request.user, pk)
    with history.doing(request.user, Action.Kind.EDIT, thing) as done:
        details.go_back(thing, request.POST.getlist("path"), by=request.user)
    history.tell(
        request,
        _("Now it's what %(source_name)s says.") % {"source_name": lookup.source_name(thing.source) or _("the source")},
        done,
    )
    return redirect("item", pk)


@require_POST
def item_refresh(request, pk):
    thing = open_to_change(request.user, pk)
    if thing.source not in lookup.asked_again():
        raise Http404
    name = lookup.source_name(thing.source)
    try:
        changed = refresh(thing)
    except lookup.SourceError as exc:
        messages.error(request, str(exc))
    else:
        history.tell(
            request,
            _("Updated from %(name)s.") % {"name": name}
            if changed
            else _("%(name)s has nothing new.") % {"name": name},
            history.adopt(request.user, thing) if changed else None,
        )
    return redirect("item", pk)


def item_waiting(request, pk):
    """Whether what a thing still lacks is there. The thing's page asks this while it is open, and a button on it
    tries again or stops trying."""
    thing = open_to_change(request.user, pk)
    waiting = Unfilled.objects.select_related("user").filter(item=thing).first()
    if request.method == "POST":
        if waiting and "leave" in request.POST:
            waiting.delete()
        elif waiting and (problem := filling.look_up(waiting, thing)):
            says = str(problem) if isinstance(problem, lookup.SourceError) else _("That didn't work. Try again later.")
            messages.error(request, says)
        else:
            messages.success(request, _("Its cover and details are here."))
        return redirect("item", pk)
    if waiting and not waiting.tries:
        return HttpResponse(status=204)
    return render(request, "_still_coming.html", {"item": thing, "waiting": waiting, "asked": True})


@require_POST
def item_price(request, pk):
    """Asks what it sells for now."""
    thing = open_to_change(request.user, pk)
    if not values.can_ask(thing, request.user):
        raise Http404
    try:
        found = values.ask(thing)
    except lookup.SourceError as exc:
        messages.error(request, str(exc))
    else:
        if found.amount is not None and found.found_at < found.asked_at:
            messages.info(request, _("Nobody has a newer price for it."))
        elif found.amount is not None and found.holder in (None, request.user):
            messages.success(
                request, _("%(source_name)s has a price for it.") % {"source_name": lookup.source_name(found.source)}
            )
        else:
            messages.info(request, _("Nobody has a price for it."))
    return redirect("item", pk)


def item_price_coming(request, pk):
    """The first price of what was just added, for the page that waits for it. Nothing while it isn't there."""
    thing = open_to_change(request.user, pk)
    if not values.can_ask(thing, request.user):
        raise Http404
    if values.is_coming(thing):
        return HttpResponse(status=204)
    private.withhold(request.user, thing)
    values.tell(request.user, thing)
    source = lookup.source_name(thing.market.source) if thing.market else ""
    return render(request, "_market.html", {"item": thing, "market_source": source, "asked": True})


@require_POST
def item_same(request, pk):
    """Says that a thing is another edition of something, or that it isn't what it was taken for."""
    thing = open_to_change(request.user, pk)
    other = request.POST.get("other", "")
    if "apart" in request.POST:
        said = _("It stands on its own now.")
        with history.doing(request.user, Action.Kind.EDIT, thing) as done:
            thing.same_as = f"apart|{thing.pk}"
            thing.save()
    else:
        same = open_item(request.user, number(other))
        if same.collection.type_id != thing.collection.type_id or not same.work_key:
            raise Http404
        said = _("Now an edition of %(title)s.") % {"title": same.title}
        with history.doing(request.user, Action.Kind.EDIT, thing, same) as done:
            thing.same_as = same.work_key
            if same.can_change(request.user) and not same.same_as:
                # So that they stay together when the other one's title changes.
                same.same_as = same.work_key
                same.save()
            thing.save()
    history.tell(request, said, done)
    return redirect("item", pk)


TO_PICK = 100


def _open_box(user, pk):
    """A thing that others can go in."""
    box = open_to_change(user, pk)
    if box.box_id:
        raise Http404
    return box


def item_contents(request, pk):
    """What is in a box set: look it up, type it, or put in what is here already."""
    box = _open_box(request.user, pk)
    shelf = box.collection
    can_find = not shelf.type.by_hand and shelf.type.lookup != "barcode"
    if request.method == "POST":
        if out := request.POST.get("out"):
            thing = get_object_or_404(box.contents, pk=number(out))
            with history.doing(request.user, Action.Kind.BOX, thing) as doing:
                boxes.take_out(thing)
            history.tell(request, _("%(called)s is out of the box now.") % {"called": thing.called}, doing)
        elif "titles" in request.POST:
            with history.doing(request.user, Action.Kind.ADD, box) as doing:
                made = boxes.add_titles(box, request.POST["titles"], by=request.user)
            if can_find:
                Unfilled.objects.bulk_create([Unfilled(item=thing, user=request.user) for thing in made])
            done = ngettext("%(total)s thing added.", "%(total)s things added.", len(made)) % {"total": len(made)}
            _said(request, done if made else "", _("Type a title that isn't in there yet."), doing)
        else:
            things = list(shelf.items.filter(pk__in=numbers(request.POST.getlist("item"))))
            for thing in things:
                thing.collection = shelf
            with history.doing(request.user, Action.Kind.BOX, box, *things) as doing:
                put = boxes.fill(box, things, by=request.user)
            done = ngettext("%(total)s thing put in the box.", "%(total)s things put in the box.", put) % {"total": put}
            _said(request, done if put else "", _("Tick what is in the box."), doing)
        return redirect("item_contents", pk)
    contents = list(box.contents.order_by("series_place", "year", "sort_title", "pk"))
    query = request.GET.get("q", "").strip()
    others = matching(shelf.items.filter(box=None).exclude(pk=pk), query, Places(request.user), [shelf])
    found = []
    for thing in others.select_related("owner").filter(contents=None).order_by("sort_title", "pk"):
        thing.collection = shelf
        if thing.belongs_to == box.belongs_to and thing.can_change(request.user):
            found.append(thing)
    context = {
        "item": box, "shelf": shelf, "contents": contents, "found": found[:TO_PICK], "query": query,
        "more": len(found) - TO_PICK, "can_look": not shelf.type.by_hand,
        "can_find": can_find,
    }  # fmt: skip
    return render(request, "item_contents.html", context)


def _said(request, done: str, nothing: str, doing) -> None:
    if done:
        history.tell(request, done, doing)
    else:
        messages.error(request, nothing)


@require_POST
def item_out(request, pk):
    """Takes one thing out of the box it is in."""
    thing = open_to_change(request.user, pk)
    with history.doing(request.user, Action.Kind.BOX, thing) as done:
        boxes.take_out(thing)
    history.tell(request, _("It stands on its own now."), done)
    return redirect("item", pk)


@require_POST
def item_one_more(request, pk):
    """Counts one more copy that is just like this one, or as many as it says."""
    thing = open_to_change(request.user, pk)
    if thing.box_id:
        raise Http404
    photo = photo_views.scanned(request, thing.collection)
    if photo or copies.has_own_photo(thing):
        return _one_more_beside(request, thing, photo)
    with history.doing(request.user, Action.Kind.ADD, thing) as done:
        before = thing.copies
        copies.count_more(thing, asked.how_many(request.POST.get("copies"), copies.MOST))
    into = into_bundle.put_new(request, thing, thing.copies - before)
    history.tell(
        request, _("That makes %(copies)s copies of %(title)s.") % {"copies": thing.copies, "title": thing.title}, done
    )
    after = (
        redirect("item_find", thing.collection_id)
        if {"adding", "candidate"} & set(request.POST)
        else redirect("item", pk)
    )
    return popups.says(
        after, "_added.html", {"item": thing, "counted": True, "into": into, "undo": history.button(done)}
    )


def _one_more_beside(request, thing, photo):
    """One more copy, or several, where a photo says which is which: the one in the *photo* that was taken while
    scanning is a copy of its own, and nothing is counted with a copy that has a photo."""
    many = asked.how_many(request.POST.get("copies"), copies.MOST)

    def new(count: int) -> Item:
        item = Item(collection=thing.collection, added_by=request.user, owner=thing.owner, place=thing.place)
        copies.start_like(item, thing, by=request.user)
        item.copies = count
        item.save()
        history.made(item)
        copies.copy_cover(item, thing)
        values.soon(item)
        return item

    with history.doing(request.user, Action.Kind.ADD, thing) as done:
        item, pile, rest = None, None, many
        if photo:
            item, rest = new(1), many - 1
            photo_views.keep(item, photo, by=request.user, caption=_("The front"))
        if rest:
            pile = thing
            if copies.has_own_photo(thing):
                pile = copies.alike(thing, rest, thing.place, by=request.user, noted=False)
            if pile:
                copies.count_more(pile, rest)
            else:
                pile = new(rest)
    into = into_bundle.put_new(request, item, 1) if item else None
    if pile:
        into = into_bundle.put_new(request, pile, rest) or into
    item = item or pile
    said = _("%(copies)s copies of %(called)s added.") if many > 1 else _("%(called)s added.")
    history.tell(request, said % {"copies": many, "called": item.called}, done)
    context = {"item": item, "many": many, "into": into, "undo": history.button(done)}
    adding = {"adding", "candidate"} & set(request.POST)
    after = redirect("item_find", thing.collection_id) if adding else redirect("item", item.pk)
    return popups.says(after, "_added.html", context)


@require_POST
def item_apart(request, pk):
    """Takes one out of several copies, to say how that one differs."""
    thing = open_to_change(request.user, pk)
    with history.doing(request.user, Action.Kind.APART, thing) as done:
        apart = copies.set_apart(thing, by=request.user)
    if apart is None:
        messages.error(request, _("There is only one copy."))
        return redirect("item", pk)
    history.tell(request, _("This copy stands on its own now. Say how it differs from the rest."), done)
    return redirect("item_edit", apart.pk)


@require_POST
def item_spread(request, pk):
    """Puts some copies of a card in another place, out of the ones that are together somewhere."""
    thing = open_item(request.user, pk)
    pile = open_to_change(request.user, number(request.POST.get("from", str(pk))))
    seen, wanted = Places(request.user), request.POST.get("to", "")
    place = seen.get(wanted)
    seen.tell(pile)
    whereabouts.tell(request.user, [pile])
    known = whereabouts.movable(request.user, [pile], seen)
    if not known or not (pile.pk == thing.pk or copies.one_card(thing, pile)) or (wanted and not place):
        raise Http404
    many = min(asked.how_many(request.POST.get("many"), copies.MOST), pile.free)
    if pile.place_id == (place and place.pk):
        messages.error(request, _("They are there already."))
        return redirect("item", pk)
    with history.doing(request.user, Action.Kind.PLACE, pile) as done:
        whereabouts.move(pile, many, place, by=request.user)
    said = ngettext("%(many)s copy moved.", "%(many)s copies moved.", many) % {"many": many}
    history.tell(request, said, done)
    return redirect("item", pk)


@require_POST
def item_place(request, pk):
    """Says where a thing is now, which in a family isn't only for its owner to say."""
    thing = open_item(request.user, pk)
    seen = Places(request.user)
    if thing.box_id or not seen.can_tell(thing):
        raise PermissionDenied
    place = seen.get(request.POST.get("to"))
    if not place:
        raise Http404
    if not seen.can_put_in(thing, place):
        raise PermissionDenied
    if thing.place_id == place.pk:
        messages.success(request, _("%(called)s is in %(place)s already.") % {"called": thing.called, "place": place})
        return redirect("item", pk)
    with history.doing(request.user, Action.Kind.PLACE, thing) as done:
        if thing.box_id or not seen.can_put_in(thing, place):  # as it is now
            raise Clash
        put([thing], place)
    history.tell(request, _("%(called)s is in %(place)s now.") % {"called": thing.called, "place": place}, done)
    return redirect("item", pk)


@require_POST
def item_join(request, pk):
    """Counts another copy together with this one."""
    thing = open_to_change(request.user, pk)
    other = open_to_change(request.user, number(request.POST.get("other", "")))
    if not copies.can_join(thing, other, request.user):
        raise Http404
    with history.doing(request.user, Action.Kind.JOIN, thing, other) as done:
        if not copies.can_join(thing, other, request.user):
            raise Clash
        differ = copies.join(thing, other, by=request.user)
    if differ:
        messages.error(
            request,
            _("These two differ, so they stay apart: %(what)s. Make that the same on both first.")
            % {"what": ", ".join(differ)},
        )
    else:
        thing.refresh_from_db(fields=["copies"])
        said = _("That makes %(copies)s copies of %(title)s.") % {"copies": thing.copies, "title": thing.title}
        history.tell(request, said, done)
    return redirect("item", pk)


@require_POST
def picture_add(request, pk):
    thing = open_to_change(request.user, pk)
    form = PictureForm(request.POST, request.FILES)
    if thing.pictures.count() >= covers.MOST:
        messages.error(
            request, _("A thing can have up to %(most)s pictures. Remove one first.") % {"most": covers.MOST}
        )
    elif form.is_valid():
        with history.doing(request.user, Action.Kind.PICTURE, thing) as done:
            given = form.cleaned_data
            picture = covers.add(thing, given["picture"], by=request.user, caption=given["caption"])
            history.note(thing, "picture", None, picture.name)
            if not thing.cover:
                with details.changing(thing, by=request.user):
                    covers.choose(thing, picture)
        history.tell(request, _("Picture added."), done)
        if art_views.is_next(thing):
            return redirect("art_cut", pk, picture.pk)
    else:
        messages.error(request, " ".join(form.errors.get("picture", [_("Choose a picture.")])))
    return redirect("item", pk)


@require_POST
def picture_change(request, pk, picture):
    """Makes a picture the cover, or takes it away."""
    thing = open_to_change(request.user, pk)
    chosen = get_object_or_404(thing.pictures, pk=picture)
    with history.doing(request.user, Action.Kind.PICTURE, thing) as done, details.changing(thing, by=request.user):
        if "remove" in request.POST:
            covers.drop(thing, chosen)
        else:
            covers.choose(thing, chosen)
    history.tell(request, _("Picture removed.") if "remove" in request.POST else _("That's the cover now."), done)
    return redirect("item", pk)


def item_spine(request, pk):
    """The spine of a thing on its shelf: take it from one of its pictures or a new one, or go back to a drawn one."""
    thing = open_to_change(request.user, pk)
    form = PictureForm(request.POST or None, request.FILES or None)
    if "remove" in request.POST:
        with history.doing(request.user, Action.Kind.PICTURE, thing) as done:
            spines.drop(thing)
        history.tell(request, _("The spine is drawn again."), done)
        return redirect("item", pk)
    full = thing.pictures.count() >= covers.MOST
    if request.method == "POST" and not full and form.is_valid():
        picture = covers.add(thing, form.cleaned_data["picture"], by=request.user, caption=_("Its spine"))
        return redirect("spine_cut", pk, picture.pk)
    context = {
        "item": thing, "shelf": thing.collection, "wall_style": looks.wall_style(thing.collection.wall), "form": form,
        "pictures": thing.pictures.all(), "full": full, "most": covers.MOST,
    }  # fmt: skip
    return render(request, "item_spine.html", context)


NO_GUESS = [(35, 10), (65, 10), (65, 90), (35, 90)]  # somewhere to start from


def spine_cut(request, pk, picture):
    """Shows where the spine seems to be in a picture, to put right or keep."""
    thing = open_to_change(request.user, pk)
    chosen = get_object_or_404(thing.pictures, pk=picture)
    if (whole := covers.opened(chosen)) is None:
        raise Http404
    guesses, which = [], 0
    if request.method != "POST":
        guesses = spines.guesses(whole)
        which = number(request.GET.get("guess")) % max(1, len(guesses))
    corners = guesses[which] if guesses else NO_GUESS
    form = CutForm(request.POST if request.method == "POST" else None, picture=whole, corners=corners)
    if form.is_valid():
        with history.doing(request.user, Action.Kind.PICTURE, thing) as done:
            spines.keep(thing, form.part, own=True)
        history.tell(request, _("That's its spine on the shelf now."), done)
        return redirect("item_spine", pk)
    context = {
        "item": thing, "shelf": thing.collection, "wall_style": looks.wall_style(thing.collection.wall), "form": form,
        "picture": chosen, "found": bool(guesses), "next": (which + 1) % max(1, len(guesses)),
        "guesses": json.dumps([[[round(place, 1) for place in corner] for corner in one] for one in guesses]),
    }  # fmt: skip
    return render(request, "spine_cut.html", context)


@require_POST
def item_move(request, pk):
    thing = open_item(request.user, pk)
    if not thing.can_move(request.user):
        raise PermissionDenied
    target = next((s for s in targets_for(request.user, thing) if str(s.pk) == request.POST.get("to")), None)
    if target is None:
        messages.error(request, _("Choose where to move it."))
        return redirect("item", pk)
    along = additions.that_go_along(thing, request.user) if "along" in request.POST else []
    with history.doing(request.user, Action.Kind.MOVE, thing) as done:
        for one in [thing, *(one for one in along if one.can_move(request.user))]:
            move_to(one, target, by=request.user)
    history.tell(request, _("%(title)s is in %(name)s now.") % {"title": thing.title, "name": target.name}, done)
    return redirect("item", pk)


def item_edit(request, pk):
    thing = open_to_change(request.user, pk)
    if request.method != "POST":
        return _edit_page(request, thing, _edit_form(request, thing))
    # Held before it is read, so that the form lies beside what others saved until now.
    with history.doing(request.user, Action.Kind.EDIT, pk) as done:
        thing = open_to_change(request.user, pk)
        before = details.snapshot(thing)
        form = _edit_form(request, thing)
        if not form.is_valid():
            return _edit_page(request, thing, form)
        form.put()
        if form.cleaned_data["cover_file"]:
            photo = covers.add(thing, form.cleaned_data["cover_file"], by=request.user)
            covers.choose(thing, photo)
        elif "cover_clear" in request.POST and (shown := thing.pictures.filter(name=thing.cover).first()):
            covers.drop(thing, shown)
        details.save(thing, before, by=request.user)
    values.soon(thing)  # another grade or finish has another price
    history.tell(request, _("Saved."), done)
    if form.cleaned_data["cover_file"] and art_views.is_next(thing):
        return redirect("art_cut", pk, photo.pk)
    return redirect("item", pk)


def _edit_form(request, thing) -> ItemForm:
    owners = owners_for(thing.collection, request.user)
    if thing.belongs_to not in owners:
        owners = []
    given = (request.POST, request.FILES) if request.method == "POST" else ()
    return ItemForm(
        *given, instance=thing, shelf=thing.collection, seen=Places(request.user), owners=owners,
    )  # fmt: skip


def _edit_page(request, thing, form):
    context = {"form": form, "shelf": thing.collection, "item": thing, "box": thing.box}
    return render(request, "item_form.html", context)
