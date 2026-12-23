from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.db import connection
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from hoardstuff import lookup

from . import collecting, covers, identifiers, looks
from .forms import CollectionForm, ItemForm, OwnFieldsForm, ShareForm, TypeForm
from .models import Collection, CollectionType, Item, Membership, PersonalType

VIEWS = {"shelf": "Shelf", "covers": "Covers", "list": "List"}
SORTS = {
    "title": ("Title", ["sort_title", "pk"]),
    "maker": ("", ["maker", "year", "sort_title"]),
    "year": ("Year", ["year", "sort_title"]),
    "new": ("Newest here", ["-added_at", "-pk"]),
}
PER_PAGE = 120
ON_HOME = 60


def _collections(user):
    return Collection.objects.visible_to(user).select_related("type", "owner").prefetch_related("memberships__user")


def _open(user, pk: int, *roles: str) -> Collection:
    """The collection, if *user* may use it this way. Who can't see it is told it doesn't exist."""
    found = get_object_or_404(_collections(user), pk=pk)
    found.role = found.role_of(user)
    if roles and found.role not in roles:
        raise PermissionDenied
    return found


def _open_item(user, pk: int, *roles: str) -> Item:
    item = get_object_or_404(Item, pk=pk)
    item.collection = _open(user, item.collection_id, *roles)
    return item


EDIT = ("owner", "editor")


@login_not_required
def health(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return HttpResponse("ok", content_type="text/plain")


def home(request):
    everything = list(_collections(request.user).annotate(total=Count("items", distinct=True)))
    off = collecting.turned_off(request.user)
    shelves = [shelf for shelf in everything if shelf.type_id not in off]
    for shelf in shelves:
        shelf.role = shelf.role_of(request.user)
        shelf.wall_style = looks.wall_style(shelf.wall)
        shelf.shown = list(shelf.items.order_by("sort_title", "pk")[:ON_HOME])
        for item in shelf.shown:
            item.collection = shelf
    context = {"shelves": shelves, "hidden": [shelf for shelf in everything if shelf.type_id in off]}
    if not shelves:
        context["types"] = _offered(request.user)
    return render(request, "home.html", context)


def _offered(user) -> list[CollectionType]:
    """The types to start a collection of: the ones they collect, or the built-in ones for someone new."""
    kinds = collecting.types_for(user)
    return [kind for kind in kinds if kind.on] or [kind for kind in kinds if kind.builtin]


def _matching(items, query: str):
    for word in query.lower().split():
        items = items.filter(search_text__contains=word)
    return items


def search(request):
    query = request.GET.get("q", "").strip()
    off = collecting.turned_off(request.user)
    mine = {c.pk: c for c in _collections(request.user).exclude(type__in=off)}
    found = Item.objects.none()
    if query:
        found = Item.objects.filter(collection__in=mine)
        if identifier := identifiers.parse(query):
            found = found.filter(identifier=identifier)
        else:
            found = _matching(found, query)
    page = Paginator(found.order_by("sort_title", "pk"), PER_PAGE).get_page(request.GET.get("page"))
    for item in page:
        item.collection = mine[item.collection_id]
    return render(request, "search.html", {"query": query, "page": page})


def collection(request, pk):
    shelf = _open(request.user, pk)
    view = request.GET.get("view") or request.session.get("view", "shelf")
    view = view if view in VIEWS else "shelf"
    if request.session.get("view") != view:
        request.session["view"] = view
    sort = request.GET.get("sort", "title")
    sort = sort if sort in SORTS else "title"
    query = request.GET.get("q", "").strip()
    only = request.GET.get("only", "")
    whose = request.GET.get("whose", "")

    items = _matching(shelf.items.all(), query)
    if (field := shelf.type.filter_field) and only in field["options"]:
        items = items.filter(**{f"data__{field['key']}": only})
    else:
        only = ""
    if whose == "everyone":
        items = items.filter(owner=None)
    elif whose in {str(person.pk) for person in shelf.people}:
        items = items.filter(owner=whose)
    else:
        whose = ""
    page = Paginator(items.select_related("owner").order_by(*SORTS[sort][1]), PER_PAGE).get_page(
        request.GET.get("page")
    )
    for item in page:
        item.collection = shelf
    kept = request.GET.copy()
    kept.pop("page", None)
    kept.pop("view", None)
    sorts = [(key, label or shelf.type.maker_label or "Made by") for key, (label, _) in SORTS.items()]
    return render(
        request,
        "collection.html",
        {
            "shelf": shelf, "wall_style": looks.wall_style(shelf.wall), "page": page, "view": view, "views": VIEWS,
            "sort": sort, "sorts": sorts, "query": query, "only": only, "field": field, "kept": kept.urlencode(),
            "total": shelf.items.count(), "whose": whose,
        },
    )  # fmt: skip


def _next_wall(user) -> str:
    """The paint this person's collections use least."""
    used = list(Collection.objects.filter(owner=user).values_list("wall", flat=True))
    return min(looks.WALLS, key=used.count)


def collection_new(request):
    start = {"wall": _next_wall(request.user)}
    kinds = _offered(request.user)
    asked = Q(slug=request.GET.get("type", ""))
    if request.POST.get("type", "").isdecimal():
        asked = Q(pk=request.POST["type"])
    if kind := CollectionType.objects.filter(asked).first():
        start |= {"type": kind, "name": kind.name}
        if kind not in kinds:
            kinds.append(kind)
    form = CollectionForm(request.POST or None, initial=start, kinds=kinds)
    if form.is_valid():
        form.instance.owner = request.user
        shelf = form.save()
        collecting.turn_on(request.user, shelf.type)
        return redirect("item_find", shelf.pk)
    return render(request, "collection_form.html", {"form": form, "walls": looks.WALLS})


def collection_settings(request, pk):
    shelf = _open(request.user, pk, "owner")
    form = CollectionForm(request.POST or None, instance=shelf)
    if form.is_valid():
        form.save()
        messages.success(request, "Saved.")
        return redirect("collection", pk)
    return render(
        request,
        "collection_form.html",
        {"form": form, "shelf": shelf, "walls": looks.WALLS, "share": ShareForm(collection=shelf),
         "roles": Membership.Role.choices, "total": shelf.items.count()},
    )  # fmt: skip


@require_POST
def collection_sharing(request, pk):
    shelf = _open(request.user, pk, "owner")
    if member := request.POST.get("member"):
        membership = get_object_or_404(shelf.memberships, pk=member)
        if "remove" in request.POST:
            membership.delete()
            messages.success(request, f"{membership.user} can't see this collection any more.")
        elif request.POST.get("role") in Membership.Role.values:
            membership.role = request.POST["role"]
            membership.save()
            messages.success(request, "Saved.")
    else:
        form = ShareForm(request.POST, collection=shelf)
        if form.is_valid():
            shelf.memberships.create(user=form.cleaned_data["user"], role=form.cleaned_data["role"])
            messages.success(request, f"Shared with {form.cleaned_data['user']}.")
        else:
            messages.error(request, "Choose someone to share with.")
    return redirect("collection_settings", pk)


@require_POST
def collection_delete(request, pk):
    shelf = _open(request.user, pk, "owner")
    if request.POST.get("confirm", "").strip() != shelf.name:
        messages.error(request, "Type the collection's name to delete it.")
        return redirect("collection_settings", pk)
    pictures = list(shelf.items.exclude(cover="").values_list("cover", flat=True))
    shelf.delete()
    for name in pictures:
        covers.remove(name)
    messages.success(request, f"{shelf.name} deleted.")
    return redirect("home")


# ---- adding things


def _owned(shelf, candidates) -> None:
    """Marks the candidates this collection already has."""
    for found in candidates:
        same = Q(source=found.source, source_id=found.source_id) if found.source_id else Q(pk=None)
        if found.identifier:
            same |= Q(identifier=found.identifier)
        found.owned = shelf.items.filter(same).select_related("owner").first()


def _adding_for(request, shelf):
    """Whose things this person is adding to a shared collection. Remembered while they work through a pile."""
    key = f"adding-for-{shelf.pk}"
    if "whose" in request.GET:
        request.session[key] = request.GET["whose"]
    return next((person for person in shelf.people if str(person.pk) == request.session.get(key)), None)


def item_find(request, pk):
    shelf = _open(request.user, pk, *EDIT)
    if shelf.type.lookup == CollectionType.Lookup.NONE:
        return redirect("item_new", pk)
    query = request.GET.get("q", "").strip()[:200]
    result = None
    if query:
        result = lookup.find(shelf.type.lookup, query)
        _owned(shelf, result.candidates)
        for found in result.candidates:
            found.look = looks.of(Item(collection=shelf, title=found.title, maker=found.maker, data=found.data))
    context = {"shelf": shelf, "query": query, "result": result, "wall_style": looks.wall_style(shelf.wall)}
    context["whose"] = _adding_for(request, shelf)
    if request.headers.get("X-Fragment"):
        return render(request, "_results.html", context)
    recent = shelf.items.filter(added_by=request.user, added_at__gte=timezone.now() - timedelta(hours=12))
    context["recent"] = list(recent.order_by("-added_at", "-pk")[:12])
    for item in context["recent"]:
        item.collection = shelf
    return render(request, "item_find.html", context)


def _candidate(request) -> lookup.Candidate:
    """The result someone picked. It is signed, so it is one this server found."""
    try:
        return lookup.enrich(lookup.Candidate.unsign(request.POST.get("candidate", "")))
    except lookup.BadCandidate as exc:
        raise Http404("This result is too old. Search again.") from exc


def _fill(item: Item, found: lookup.Candidate) -> None:
    # Only the type's own fields. The ones people added are theirs to fill in.
    allowed = {field["key"] for field in item.collection.type.fields}
    item.title, item.maker = found.title[:300], found.maker[:300]
    item.year, item.identifier = found.year, found.identifier
    item.data = {key: value for key, value in found.data.items() if key in allowed and value not in (None, "")}
    item.source, item.source_id, item.source_url = found.source, found.source_id, found.source_url


@require_POST
def item_quick_add(request, pk):
    shelf = _open(request.user, pk, *EDIT)
    found = _candidate(request)
    item = Item(collection=shelf, added_by=request.user, owner=_adding_for(request, shelf))
    _fill(item, found)
    if found.cover_url:
        covers.attach_from(item, found.cover_url)
    item.save()
    if request.headers.get("X-Fragment"):
        return render(request, "_added.html", {"item": item})
    messages.success(request, f"{item.title} added.")
    return redirect("item_find", pk)


def item_new(request, pk):
    """The full form: empty, or filled in from a result to check before saving."""
    shelf = _open(request.user, pk, *EDIT)
    item = Item(collection=shelf, added_by=request.user, owner=_adding_for(request, shelf))
    found = None
    if request.POST.get("candidate"):
        found = _candidate(request)
        _fill(item, found)
    saving = request.method == "POST" and "save" in request.POST
    if not saving and not found:
        item.identifier = identifiers.parse(request.GET.get("identifier", "")) or ""
        item.title = request.GET.get("title", "")[:300]
    form = ItemForm(request.POST if saving else None, request.FILES or None, instance=item, shelf=shelf)
    if saving and form.is_valid():
        if found and found.cover_url and not form.cleaned_data["cover_file"]:
            covers.attach_from(item, found.cover_url)
        form.save()
        if "another" in request.POST:
            request.session[f"adding-for-{pk}"] = str(item.owner_id or "")
        messages.success(request, f"{item.title} added.")
        return redirect("item_find", pk) if "another" in request.POST else redirect("item", item.pk)
    context = {"form": form, "shelf": shelf, "found": found, "candidate": request.POST.get("candidate", "")}
    return render(request, "item_form.html", context)


# ---- one thing


def item(request, pk):
    thing = _open_item(request.user, pk)
    others = Item.objects.none()
    if thing.maker:
        others = thing.collection.items.filter(maker=thing.maker).exclude(pk=pk).order_by("year", "sort_title")[:12]
    others = list(others)
    for other in others:
        other.collection = thing.collection
    context = {
        "item": thing, "shelf": thing.collection, "wall_style": looks.wall_style(thing.collection.wall),
        "others": others, "source_name": lookup.source_name(thing.source), "can_edit": thing.collection.role in EDIT,
    }  # fmt: skip
    return render(request, "item.html", context)


def item_edit(request, pk):
    thing = _open_item(request.user, pk, *EDIT)
    form = ItemForm(request.POST or None, request.FILES or None, instance=thing, shelf=thing.collection)
    if request.method == "POST" and form.is_valid():
        if "cover_clear" in request.POST and not form.cleaned_data["cover_file"]:
            covers.remove(thing.cover)
            thing.cover = thing.cover_color = ""
        form.save()
        messages.success(request, "Saved.")
        return redirect("item", pk)
    return render(request, "item_form.html", {"form": form, "shelf": thing.collection, "item": thing})


@require_POST
def item_delete(request, pk):
    thing = _open_item(request.user, pk, *EDIT)
    thing.delete()
    covers.remove(thing.cover)
    messages.success(request, f"{thing.title} removed.")
    return redirect("collection", thing.collection_id)


def item_cover(request, pk, name):
    thing = _open_item(request.user, pk)
    small = name.endswith("-s.jpg")
    if not thing.cover or name.replace("-s.jpg", ".jpg") != thing.cover:
        raise Http404
    try:
        picture = default_storage.open(covers.path(thing.cover, "-s" if small else ""))
    except FileNotFoundError as exc:
        raise Http404 from exc
    # A new picture gets a new name, so a browser can keep this one.
    return FileResponse(
        picture, content_type="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"}
    )


# ---- types


def types(request):
    if request.method == "POST":
        family = set(request.POST.getlist("family")) if request.user.is_staff else None
        collecting.choose(request.user, set(request.POST.getlist("mine")), family)
        messages.success(request, "Saved.")
        return redirect("types")
    everything = collecting.types_for(request.user)
    for kind in everything:
        kind.editable = kind.can_edit(request.user)
    return render(request, "types.html", {"types": everything})


def type_fields(request, pk):
    """What a type keeps, and the fields this person adds to it for their own collections."""
    kind = get_object_or_404(CollectionType, pk=pk)
    personal = PersonalType.objects.filter(user=request.user, type=kind).first()
    form = OwnFieldsForm(request.POST or None, instance=personal or PersonalType(user=request.user, type=kind))
    if form.is_valid():
        form.save()
        messages.success(request, "Your fields are saved.")
        return redirect("types")
    context = {"form": form, "kind": kind, "rows": form.field_rows(), "kinds": form.KINDS}
    return render(request, "type_fields.html", context)


def type_edit(request, pk=None):
    kind = get_object_or_404(CollectionType, pk=pk) if pk else CollectionType(created_by=request.user)
    if pk and not kind.can_edit(request.user):
        raise PermissionDenied
    form = TypeForm(request.POST or None, instance=kind)
    if form.is_valid():
        form.save()
        messages.success(request, f"{kind.name} saved.")
        return redirect("types")
    context = {"form": form, "kind": kind, "rows": form.field_rows(), "kinds": TypeForm.KINDS}
    context["in_use"] = bool(pk) and kind.collections.exists()
    return render(request, "type_form.html", context)


@require_POST
def type_delete(request, pk):
    kind = get_object_or_404(CollectionType, pk=pk)
    if not kind.can_edit(request.user):
        raise PermissionDenied
    if kind.collections.exists():
        messages.error(request, f"{kind.name} is used by a collection, so it can't be deleted.")
        return redirect("type_edit", pk)
    kind.delete()
    messages.success(request, f"{kind.name} deleted.")
    return redirect("types")
