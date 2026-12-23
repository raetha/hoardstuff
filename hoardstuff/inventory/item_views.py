"""What can be done with one thing besides editing it: its history, its source, and its pictures."""

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from hoardstuff import lookup

from . import copies, covers, details, values
from .forms import PictureForm
from .refresh import refresh
from .views import _open_item, _open_to_change


def own_values(item) -> list[dict]:
    """Where someone's own value stands instead of what the source says."""
    known = {field.path: field for field in details.fields_of(item.collection)}
    found = [
        {"field": known[path], "mine": known[path].shown(details.read(item, path)), "theirs": known[path].shown(says)}
        for path, says in item.synced.items()
        if path in item.edited and path in known
    ]
    if "cover" in item.edited and covers.the_sources(item):
        found.append({"field": details.COVER, "mine": "your own" if item.cover else "none", "theirs": "their picture"})
    return found


def item_history(request, pk):
    thing = _open_to_change(request.user, pk)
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
    thing = _open_to_change(request.user, pk)
    number = request.POST.get("change", "")
    change = get_object_or_404(thing.changes, pk=number if number.isdecimal() else 0)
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
    messages.success(request, "Put back.")
    return redirect("item_history", pk)


@require_POST
def item_go_back(request, pk):
    """Drops someone's own values for the source's."""
    thing = _open_to_change(request.user, pk)
    details.go_back(thing, request.POST.getlist("path"), by=request.user)
    messages.success(request, f"Now it's what {lookup.source_name(thing.source) or 'the source'} says.")
    return redirect("item", pk)


@require_POST
def item_refresh(request, pk):
    thing = _open_to_change(request.user, pk)
    if thing.source not in lookup.asked_again():
        raise Http404
    name = lookup.source_name(thing.source)
    try:
        changed = refresh(thing)
    except lookup.SourceError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Updated from {name}." if changed else f"{name} has nothing new.")
    return redirect("item", pk)


@require_POST
def item_price(request, pk):
    """Asks what it sells for now."""
    thing = _open_to_change(request.user, pk)
    if not values.can_ask(thing, request.user):
        raise Http404
    try:
        found = values.ask(thing)
    except lookup.SourceError as exc:
        messages.error(request, str(exc))
    else:
        if found.amount is not None and found.holder in (None, request.user):
            messages.success(request, f"{lookup.source_name(found.source)} has a price for it.")
        else:
            messages.info(request, "Nobody has a price for it.")
    return redirect("item", pk)


@require_POST
def item_same(request, pk):
    """Says that a thing is another edition of something, or that it isn't what it was taken for."""
    thing = _open_to_change(request.user, pk)
    other = request.POST.get("other", "")
    if "apart" in request.POST:
        thing.same_as = f"apart|{thing.pk}"
        messages.success(request, "It stands on its own now.")
    else:
        same = _open_item(request.user, int(other) if other.isdecimal() else 0)
        if same.collection.type_id != thing.collection.type_id or not same.work_key:
            raise Http404
        thing.same_as = same.work_key
        if same.can_change(request.user) and not same.same_as:
            # So that they stay together when the other one's title changes.
            same.same_as = same.work_key
            same.save()
        messages.success(request, f"Now an edition of {same.title}.")
    thing.save()
    return redirect("item", pk)


@require_POST
def item_one_more(request, pk):
    """Counts one more copy that is just like this one."""
    thing = _open_to_change(request.user, pk)
    copies.count_one_more(thing)
    if request.headers.get("X-Fragment"):
        return render(request, "_added.html", {"item": thing, "counted": True})
    messages.success(request, f"That makes {thing.copies} copies of {thing.title}.")
    return redirect("item_find", thing.collection_id) if "adding" in request.POST else redirect("item", pk)


@require_POST
def item_apart(request, pk):
    """Takes one out of several copies, to say how that one differs."""
    apart = copies.set_apart(_open_to_change(request.user, pk), by=request.user)
    if apart is None:
        messages.error(request, "There is only one copy.")
        return redirect("item", pk)
    messages.success(request, "This copy stands on its own now. Say how it differs from the rest.")
    return redirect("item_edit", apart.pk)


@require_POST
def picture_add(request, pk):
    thing = _open_to_change(request.user, pk)
    form = PictureForm(request.POST, request.FILES)
    if thing.pictures.count() >= covers.MOST:
        messages.error(request, f"A thing can have up to {covers.MOST} pictures. Remove one first.")
    elif form.is_valid():
        picture = covers.add(thing, form.cleaned_data["picture"], by=request.user, caption=form.cleaned_data["caption"])
        if not thing.cover:
            with details.changing(thing, by=request.user):
                covers.choose(thing, picture)
        messages.success(request, "Picture added.")
    else:
        messages.error(request, " ".join(form.errors.get("picture", ["Choose a picture."])))
    return redirect("item", pk)


@require_POST
def picture_change(request, pk, picture):
    """Makes a picture the cover, or takes it away."""
    thing = _open_to_change(request.user, pk)
    chosen = get_object_or_404(thing.pictures, pk=picture)
    with details.changing(thing, by=request.user):
        if "remove" in request.POST:
            covers.drop(thing, chosen)
        else:
            covers.choose(thing, chosen)
    messages.success(request, "Picture removed." if "remove" in request.POST else "That's the cover now.")
    return redirect("item", pk)
