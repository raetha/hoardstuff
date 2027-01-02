"""What can be done with one thing besides editing it: its source, its box, its copies, and its pictures."""

import json

from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff import asked, lookup
from hoardstuff.actions import Refused
from hoardstuff.asked import number, numbers
from hoardstuff.importing import filling
from hoardstuff.importing.models import Unfilled

from . import (
    actions,
    art_views,
    box_actions,
    copies,
    copy_actions,
    covers,
    details,
    history,
    looks,
    private,
    spines,
    values,
)
from .access import open_item, open_to_change, owners_to_pick
from .forms import CutForm, ItemForm, PictureForm
from .models import Action
from .places import Places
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


def item_contents(request, pk):
    """What is in a box set: look it up, type it, or put in what is here already."""
    box = box_actions.open_box(request.user, pk)
    shelf = box.collection
    if request.method == "POST":
        try:
            if out := number(request.POST.get("out")):
                did = box_actions.take_out(request.user, get_object_or_404(box.contents, pk=out).pk)
            elif "titles" in request.POST:
                did = box_actions.add_titles(request.user, pk, request.POST["titles"])
            else:
                did = box_actions.put_in(request.user, pk, numbers(request.POST.getlist("item")))
        except Refused as no:
            messages.error(request, no.says)
        else:
            history.tell(request, did.says, did.done)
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
        "can_find": box_actions.can_find(shelf),
    }  # fmt: skip
    return render(request, "item_contents.html", context)


@require_POST
def item_out(request, pk):
    """Takes one thing out of the box it is in."""
    did = box_actions.take_out(request.user, pk)
    history.tell(request, did.says, did.done)
    return redirect("item", pk)


@require_POST
def item_apart(request, pk):
    """Takes one out of several copies, to say how that one differs."""
    try:
        did = copy_actions.apart(request.user, pk)
    except Refused as no:
        messages.error(request, no.says)
        return redirect("item", pk)
    history.tell(request, did.says, did.done)
    return redirect("item_edit", did.thing.pk)


@require_POST
def item_spread(request, pk):
    """Puts some copies of a card in another place, out of the ones that are together somewhere."""
    thing, wanted = open_item(request.user, pk), request.POST.get("to", "")
    pile = open_item(request.user, number(request.POST.get("from", str(pk))))
    if not (pile.pk == thing.pk or copies.one_card(thing, pile)) or (wanted and not number(wanted)):
        raise Http404
    many = asked.how_many(request.POST.get("many"), copies.MOST)
    try:
        did = copy_actions.spread(request.user, pile.pk, many, number(wanted) or None)
    except Refused as no:
        messages.error(request, no.says)
    else:
        history.tell(request, did.says, did.done)
    return redirect("item", pk)


@require_POST
def item_place(request, pk):
    """Says where a thing is now, which in a family isn't only for its owner to say."""
    try:
        did = actions.put_in(request.user, pk, number(request.POST.get("to")))
    except Refused as no:
        messages.success(request, no.says)
    else:
        history.tell(request, did.says, did.done)
    return redirect("item", pk)


@require_POST
def item_join(request, pk):
    """Counts another copy together with this one."""
    try:
        did = copy_actions.join(request.user, pk, number(request.POST.get("other", "")))
    except Refused as no:
        messages.error(request, no.says)
    else:
        history.tell(request, did.says, did.done)
    return redirect("item", pk)


@require_POST
def picture_add(request, pk):
    try:
        did = actions.add_picture(request.user, pk, lambda _thing: PictureForm(request.POST, request.FILES))
    except Refused as no:
        says = no.says or " ".join(no.form.errors.get("picture", [_("Choose a picture.")]))
        messages.error(request, says)
        return redirect("item", pk)
    history.tell(request, did.says, did.done)
    return redirect("art_cut", pk, did.beside.pk) if art_views.is_next(did.thing) else redirect("item", pk)


@require_POST
def picture_change(request, pk, picture):
    """Makes a picture the cover, or takes it away."""
    work = actions.remove_picture if "remove" in request.POST else actions.choose_cover
    did = work(request.user, pk, picture)
    history.tell(request, did.says, did.done)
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
    try:
        did = actions.move(request.user, pk, number(request.POST.get("to")), along="along" in request.POST)
    except Refused as no:
        messages.error(request, no.says)
    else:
        history.tell(request, did.says, did.done)
    return redirect("item", pk)


def item_edit(request, pk):
    if request.method != "POST":
        thing = open_to_change(request.user, pk)
        return _edit_page(request, thing, _edit_form(request, thing))
    try:
        did = actions.edit(
            request.user, pk, lambda thing: _edit_form(request, thing), uncover="cover_clear" in request.POST
        )
    except Refused as no:
        return _edit_page(request, no.form.instance, no.form)
    history.tell(request, did.says, did.done)
    if did.beside and art_views.is_next(did.thing):
        return redirect("art_cut", pk, did.beside.pk)
    return redirect("item", pk)


def _edit_form(request, thing) -> ItemForm:
    owners = owners_to_pick(thing, request.user)
    given = (request.POST, request.FILES) if request.method == "POST" else ()
    return ItemForm(
        *given, instance=thing, shelf=thing.collection, seen=Places(request.user), owners=owners,
    )  # fmt: skip


def _edit_page(request, thing, form):
    context = {"form": form, "shelf": thing.collection, "item": thing, "box": thing.box}
    return render(request, "item_form.html", context)
