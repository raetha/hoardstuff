"""What can be done with one thing besides editing it: its history, its source, and its pictures."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from hoardstuff import lookup, popups
from hoardstuff.asked import number
from hoardstuff.importing import filling
from hoardstuff.importing.models import Unfilled

from . import additions, boxes, copies, covers, details, looks, spines, values
from .access import move_to, open_item, open_to_change, owners_for, targets_for
from .forms import CutForm, ItemForm, PictureForm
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


def item_history(request, pk):
    thing = open_to_change(request.user, pk)
    # Someone else's own fields don't show after a thing has moved, so they don't show here either.
    known = {field.path: field for field in details.fields_of(thing.collection)} | {"cover": details.COVER}
    pictures = set(thing.pictures.values_list("name", flat=True))
    changes = []
    for change in thing.changes.select_related("by"):
        rows = []
        for path, (old, new) in change.values.items():
            if path not in known:
                continue
            row = {"field": known[path], "old": known[path].shown(old), "new": known[path].shown(new)}
            row["can_restore"] = details.read(thing, path) != old
            if path == "cover":
                row |= {"old": old if old in pictures else "", "new": new if new in pictures else ""}
                row["can_restore"] = row["can_restore"] and bool(row["old"])
            rows.append(row)
        if rows:
            changes.append({"change": change, "rows": rows, "source": lookup.source_name(change.source)})
    return render(request, "item_history.html", {"item": thing, "shelf": thing.collection, "changes": changes})


@require_POST
def item_restore(request, pk):
    """Puts back what a detail was before one change."""
    thing = open_to_change(request.user, pk)
    change = get_object_or_404(thing.changes, pk=number(request.POST.get("change")))
    path = request.POST.get("path", "")
    shown = {field.path for field in details.fields_of(thing.collection) if field.described} | {"cover"}
    if path not in change.values or path not in shown:
        raise Http404
    old = change.values[path][0]
    with details.changing(thing, by=request.user):
        if path == "cover":
            covers.choose(thing, get_object_or_404(thing.pictures, name=old))
        else:
            details.write(thing, path, old)
    messages.success(request, _("Put back."))
    return redirect("item_history", pk)


@require_POST
def item_go_back(request, pk):
    """Drops someone's own values for the source's."""
    thing = open_to_change(request.user, pk)
    details.go_back(thing, request.POST.getlist("path"), by=request.user)
    messages.success(
        request,
        _("Now it's what %(source_name)s says.") % {"source_name": lookup.source_name(thing.source) or _("the source")},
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
        messages.success(
            request,
            _("Updated from %(name)s.") % {"name": name}
            if changed
            else _("%(name)s has nothing new.") % {"name": name},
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
        if found.amount is not None and found.holder in (None, request.user):
            messages.success(
                request, _("%(source_name)s has a price for it.") % {"source_name": lookup.source_name(found.source)}
            )
        else:
            messages.info(request, _("Nobody has a price for it."))
    return redirect("item", pk)


@require_POST
def item_same(request, pk):
    """Says that a thing is another edition of something, or that it isn't what it was taken for."""
    thing = open_to_change(request.user, pk)
    other = request.POST.get("other", "")
    if "apart" in request.POST:
        thing.same_as = f"apart|{thing.pk}"
        messages.success(request, _("It stands on its own now."))
    else:
        same = open_item(request.user, number(other))
        if same.collection.type_id != thing.collection.type_id or not same.work_key:
            raise Http404
        thing.same_as = same.work_key
        if same.can_change(request.user) and not same.same_as:
            # So that they stay together when the other one's title changes.
            same.same_as = same.work_key
            same.save()
        messages.success(request, _("Now an edition of %(title)s.") % {"title": same.title})
    thing.save()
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
    if request.method == "POST":
        if out := request.POST.get("out"):
            thing = get_object_or_404(box.contents, pk=number(out))
            boxes.take_out(thing)
            messages.success(request, _("%(called)s is out of the box now.") % {"called": thing.called})
        elif "titles" in request.POST:
            made = boxes.add_titles(box, request.POST["titles"], by=request.user)
            if shelf.type.lookup not in ("none", "barcode"):
                Unfilled.objects.bulk_create([Unfilled(item=thing, user=request.user) for thing in made])
            done = ngettext("%(total)s thing added.", "%(total)s things added.", len(made)) % {"total": len(made)}
            _said(request, done if made else "", _("Type a title that isn't in there yet."))
        else:
            ticked = [int(pk) for pk in request.POST.getlist("item") if pk.isdecimal()]
            things = list(shelf.items.filter(pk__in=ticked))
            for thing in things:
                thing.collection = shelf
            put = boxes.fill(box, things, by=request.user)
            done = ngettext("%(total)s thing put in the box.", "%(total)s things put in the box.", put) % {"total": put}
            _said(request, done if put else "", _("Tick what is in the box."))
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
        "more": len(found) - TO_PICK, "can_look": shelf.type.lookup != shelf.type.Lookup.NONE,
        "can_find": shelf.type.lookup not in ("none", "barcode"),
    }  # fmt: skip
    return render(request, "item_contents.html", context)


def _said(request, done: str, nothing: str) -> None:
    if done:
        messages.success(request, done)
    else:
        messages.error(request, nothing)


@require_POST
def item_out(request, pk):
    """Takes one thing out of the box it is in."""
    thing = open_to_change(request.user, pk)
    boxes.take_out(thing)
    messages.success(request, _("It stands on its own now."))
    return redirect("item", pk)


@require_POST
def item_one_more(request, pk):
    """Counts one more copy that is just like this one."""
    thing = open_to_change(request.user, pk)
    if thing.box_id:
        raise Http404
    copies.count_one_more(thing)
    messages.success(
        request, _("That makes %(copies)s copies of %(title)s.") % {"copies": thing.copies, "title": thing.title}
    )
    after = redirect("item_find", thing.collection_id) if "adding" in request.POST else redirect("item", pk)
    return popups.says(after, "_added.html", {"item": thing, "counted": True})


@require_POST
def item_apart(request, pk):
    """Takes one out of several copies, to say how that one differs."""
    apart = copies.set_apart(open_to_change(request.user, pk), by=request.user)
    if apart is None:
        messages.error(request, _("There is only one copy."))
        return redirect("item", pk)
    messages.success(request, _("This copy stands on its own now. Say how it differs from the rest."))
    return redirect("item_edit", apart.pk)


@require_POST
def item_join(request, pk):
    """Counts another copy together with this one."""
    thing = open_to_change(request.user, pk)
    other = open_to_change(request.user, number(request.POST.get("other", "")))
    if not copies.can_join(thing, other, request.user):
        raise Http404
    if differ := copies.join(thing, other, by=request.user):
        messages.error(
            request,
            _("These two differ, so they stay apart: %(what)s. Make that the same on both first.")
            % {"what": ", ".join(differ)},
        )
    else:
        thing.refresh_from_db(fields=["copies"])
        messages.success(
            request, _("That makes %(copies)s copies of %(title)s.") % {"copies": thing.copies, "title": thing.title}
        )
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
        picture = covers.add(thing, form.cleaned_data["picture"], by=request.user, caption=form.cleaned_data["caption"])
        if not thing.cover:
            with details.changing(thing, by=request.user):
                covers.choose(thing, picture)
        messages.success(request, _("Picture added."))
    else:
        messages.error(request, " ".join(form.errors.get("picture", [_("Choose a picture.")])))
    return redirect("item", pk)


@require_POST
def picture_change(request, pk, picture):
    """Makes a picture the cover, or takes it away."""
    thing = open_to_change(request.user, pk)
    chosen = get_object_or_404(thing.pictures, pk=picture)
    with details.changing(thing, by=request.user):
        if "remove" in request.POST:
            covers.drop(thing, chosen)
        else:
            covers.choose(thing, chosen)
    messages.success(request, _("Picture removed.") if "remove" in request.POST else _("That's the cover now."))
    return redirect("item", pk)


def item_spine(request, pk):
    """The spine of a thing on its shelf: take it from one of its pictures or a new one, or go back to a drawn one."""
    thing = open_to_change(request.user, pk)
    form = PictureForm(request.POST or None, request.FILES or None)
    if "remove" in request.POST:
        spines.drop(thing)
        messages.success(request, _("The spine is drawn again."))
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


def spine_cut(request, pk, picture):
    """Picks which part of a picture is the spine."""
    thing = open_to_change(request.user, pk)
    chosen = get_object_or_404(thing.pictures, pk=picture)
    try:
        with default_storage.open(covers.path(chosen.name)) as stored:
            whole = covers.read(stored.read())
    except (FileNotFoundError, covers.BadPicture) as exc:  # fmt: skip
        raise Http404 from exc
    form = CutForm(request.POST if request.method == "POST" else None, picture=whole)
    if form.is_valid():
        spines.keep(thing, form.spine, own=True)
        messages.success(request, _("That's its spine on the shelf now."))
        return redirect("item_spine", pk)
    context = {
        "item": thing, "shelf": thing.collection, "wall_style": looks.wall_style(thing.collection.wall), "form": form,
        "picture": chosen,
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
    with transaction.atomic():
        for one in [thing, *(one for one in along if one.can_move(request.user))]:
            move_to(one, target, by=request.user)
    messages.success(request, _("%(title)s is in %(name)s now.") % {"title": thing.title, "name": target.name})
    return redirect("item", pk)


def item_edit(request, pk):
    thing = open_to_change(request.user, pk)
    owners = owners_for(thing.collection, request.user)
    if thing.belongs_to not in owners:
        owners = []
    before = details.snapshot(thing)
    form = ItemForm(
        request.POST or None, request.FILES or None, instance=thing, shelf=thing.collection,
        seen=Places(request.user), owners=owners,
    )  # fmt: skip
    if request.method == "POST" and form.is_valid():
        form.put()
        if form.cleaned_data["cover_file"]:
            covers.choose(thing, covers.add(thing, form.cleaned_data["cover_file"], by=request.user))
        elif "cover_clear" in request.POST and (shown := thing.pictures.filter(name=thing.cover).first()):
            covers.drop(thing, shown)
        details.save(thing, before, by=request.user)
        messages.success(request, _("Saved."))
        return redirect("item", pk)
    context = {"form": form, "shelf": thing.collection, "item": thing, "box": thing.box}
    return render(request, "item_form.html", context)
