import re
import secrets
from dataclasses import replace
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.db import connection, transaction
from django.db.models import Count, F, Q
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.csp import CSP
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext
from django.views.decorators.csp import csp_override
from django.views.decorators.http import require_POST

from hoardstuff import lookup, siteconfig
from hoardstuff.groups.models import Group

from . import (
    boxes,
    collecting,
    columns,
    copies,
    covers,
    details,
    identifiers,
    looks,
    private,
    seasons,
    values,
)  # fmt: skip
from . import series as whole_series
from .forms import CollectionForm, ItemForm, OwnFieldsForm, ShareForm, TypeForm
from .models import ADDS, CHANGES_ALL, Collection, CollectionType, Item, Membership, PersonalType
from .places import Places
from .wording import counted, said

VIEWS = {
    "shelf": gettext_lazy("Shelf"),
    "covers": gettext_lazy("Covers"),
    "list": gettext_lazy("List"),
    "series": gettext_lazy("Series"),
    "editions": gettext_lazy("Editions"),
}
SORTS = {
    "title": (gettext_lazy("Title"), ["sort_title", "pk"]),
    "maker": ("", ["maker", "year", "sort_title"]),
    "year": (gettext_lazy("Year"), ["year", "sort_title"]),
    "new": (gettext_lazy("Newest here"), ["-added_at", "-pk"]),
}
IN_EDITIONS = ["work_key", "year", "pk"]
IN_SERIES = ["series_key", F("series_place").asc(nulls_last=True), "year", "sort_title", "pk"]
PER_PAGE = 120
ON_HOME = 60
IN_A_BAY = 40


def _collections(user):
    return Collection.objects.visible_to(user).with_people()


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


def _open_to_change(user, pk: int) -> Item:
    item = _open_item(user, pk)
    if not item.can_change(user):
        raise PermissionDenied
    return item


@login_not_required
def health(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return HttpResponse("ok", content_type="text/plain")


def home(request):
    from hoardstuff.backups import schedule
    from hoardstuff.groups.views import invitations_for
    from hoardstuff.lending.views import news
    from hoardstuff.tracking.accounts import signs

    everything = list(_collections(request.user))
    held = Item.objects.filter(collection__in=[shelf.pk for shelf in everything], box=None).order_by()
    totals = dict(held.values_list("collection_id").annotate(total=Count("pk")))
    off = collecting.turned_off(request.user)
    shelves = [shelf for shelf in everything if shelf.type_id not in off]
    for shelf in shelves:
        shelf.total = totals.get(shelf.pk, 0)
        shelf.role = shelf.role_of(request.user)
        shelf.wall_style = looks.wall_style(shelf.wall)
        shelf.shown = list(shelf.items.filter(box=None).order_by("sort_title", "pk")[:ON_HOME])
        for item in shelf.shown:
            item.collection = shelf
    boxes.tell(*(item for shelf in shelves for item in shelf.shown))
    signs(request.user, shelves)
    context = {"shelves": shelves, "hidden": [shelf for shelf in everything if shelf.type_id in off]}
    context |= {"invitations": invitations_for(request.user), "loan_news": news(request.user, everything)}
    if request.user.is_staff:
        context["backup_worry"] = schedule.worry()
    if not shelves:
        context["types"] = _offered(request.user)
    return render(request, "home.html", context)


def _offered(user) -> list[CollectionType]:
    """The types to start a collection of: the ones they collect, or the built-in ones for someone new."""
    kinds = collecting.types_for(user)
    return [kind for kind in kinds if kind.on] or [kind for kind in kinds if kind.builtin]


def _not_offered(user, offered: list[CollectionType]) -> list[CollectionType]:
    """The other built-in types, such as those that came with an update. Not the ones they turned off."""
    off = collecting.turned_off(user) | {kind.pk for kind in offered}
    return [kind for kind in CollectionType.objects.filter(builtin=True) if kind.pk not in off]


MOST_WORDS = 30  # of a search that are looked for. Thousands would be more than a database takes.


def _matching(items, query: str, places: Places, shelves):
    """The things in these collections with every word of the query in them, as far as this person may know, or in
    the name of a place that they may see."""
    known = private.known_to(places.user, shelves) if query else Q()
    for word in query.lower().split()[:MOST_WORDS]:
        found = Q(search_text__contains=word) | known & Q(private_text__contains=word)
        items = items.filter(found | places.called(word))
    return items


def _seen_in_public(items, query: str):
    """Like _matching, but only in what a public page shows, so searching can't uncover the rest."""
    for word in query.split()[:MOST_WORDS]:
        items = items.filter(Q(title__icontains=word) | Q(maker__icontains=word))
    return items


def collection(request, pk):
    from hoardstuff.tracking.accounts import signs

    shelf = _open(request.user, pk)
    signs(request.user, [shelf])
    return _collection_page(request, shelf)


def _collection_page(request, shelf):
    from hoardstuff.lending import loans

    view = request.GET.get("view") or (not shelf.public and request.session.get("view")) or shelf.usual_view
    twice = _in_editions(request.user, shelf)
    missing = {"series": not shelf.items.exclude(series_key="").exists(), "editions": not twice.exists()}
    views = VIEWS | {"series": _("Sets") if shelf.type.series_label == "Set" else VIEWS["series"]}
    if view not in VIEWS or missing.get(view) and "view" not in request.GET:  # remembered from another collection
        view = shelf.usual_view
    if not shelf.public and "view" in request.GET and request.session.get("view") != view:
        request.session["view"] = view
    sort = request.GET.get("sort", "title")
    sort = sort if sort in SORTS else "title"
    query = request.GET.get("q", "").strip()
    only = request.GET.get("only", "")
    whose = request.GET.get("whose", "")
    where = request.GET.get("where", "")

    places = None if shelf.public else Places(request.user)
    items = shelf.items.all()
    items = _seen_in_public(items, query) if shelf.public else _matching(items, query, places, [shelf])
    used = places.used_by(shelf.items) if places else []
    if used and where == "none":
        items = items.filter(places.without())
    elif places and (place := places.get(where)):
        items = items.filter(place__in=places.within(place))
    else:
        where = ""
    if (field := shelf.type.filter_field) and only in field["options"]:
        items = items.filter(**{f"data__{field['key']}": only})
    else:
        only = ""
    people = [] if shelf.public else shelf.people
    if whose == "everyone" and shelf.joint and people:
        items = items.filter(owner=None)
    elif whose in {str(person.pk) for person in people}:
        unmarked = Q(owner=None) if whose == str(shelf.owner_id) and not shelf.joint else Q(pk=None)
        items = items.filter(Q(owner=whose) | unmarked)
    else:
        whose = ""
    series = request.GET.get("series", "").strip().lower()
    if series:
        items = items.filter(series_key=series)
    if view == "series":
        items = items.exclude(series_key="")
    if view == "editions":
        # Everything someone can see of a work that is in here, also what stands in other collections.
        here = items.filter(work_key__in=twice.values("work_key")).order_by().values("work_key")
        items = _alongside(request.user, shelf).filter(work_key__in=here)
    if not query and not series and view not in ("series", "editions"):
        items = items.filter(box=None)  # what is in a box isn't on the shelf by itself, but can be found
    order = IN_SERIES if series or view == "series" else IN_EDITIONS if view == "editions" else SORTS[sort][1]
    page = Paginator(items.select_related("owner", "box").order_by(*order), PER_PAGE).get_page(request.GET.get("page"))
    elsewhere = {}
    if any(item.collection_id != shelf.pk for item in page):
        elsewhere = {other.pk: other for other in _collections(request.user).filter(type=shelf.type_id)}
    for item in page:
        item.collection = elsewhere.get(item.collection_id, shelf)
    boxes.tell(*page)
    if places:
        places.tell(*page)
    if view == "editions" and not shelf.public:
        copies.tell_whose(request.user, *page)
    if not shelf.public:
        loans.tell(request.user, *page)
    table = {}
    if view == "list":
        if not shelf.public:
            private.withhold(request.user, *page)
        fixed = "" if series else sort
        table = {"columns": columns.fill(page), "headings": columns.headings(request, shelf.type.maker_label, fixed)}
    sets = []
    if view == "series":
        sets = _in_sets(request.user, shelf, page, gaps=not (shelf.public or query or only or whose or where))
    kept = request.GET.copy()
    kept.pop("page", None)
    kept.pop("view", None)
    sorts = [(key, label or said(shelf.type.maker_label) or _("Made by")) for key, (label, _by) in SORTS.items()]
    return render(
        request,
        "collection.html",
        {
            "shelf": shelf, "wall_style": looks.wall_style(shelf.wall), "page": page, "view": view,
            "views": {key: label for key, label in views.items() if key == view or not missing.get(key)},
            "series": series, "sets": sets,
            "sort": sort, "sorts": sorts, "query": query, "only": only, "field": field, "kept": kept.urlencode(),
            "total": shelf.items.filter(box=None).count(), "inside": shelf.items.exclude(box=None).count(),
            "whose": whose, "where": where, "used": used,
            "people": people if len(people) > 1 else [], **table,
        },
    )  # fmt: skip


def _in_sets(user, shelf, page, *, gaps: bool) -> list[dict]:
    """The things on this page by series, with *gaps* for what is missing from each."""
    sets = {}
    for item in page:
        sets.setdefault(item.series_key, []).append(item)
    layouts = whole_series.lay_out(user, shelf, list(sets)) if gaps else {}
    found = []
    for key, items in sets.items():
        layout, row = layouts.get(key), items
        if layout:
            whole = layout.on_shelf(shelf)
            here = {thing.pk for thing in whole if isinstance(thing, Item) and thing.series_key == key}
            if here == {item.pk for item in items}:  # and not partly on another page
                row = whole
        found.append({"key": key, "name": items[0].series, "items": items, "row": row, "layout": layout})
    return found


def _alongside(user, shelf):
    """The things to compare editions with: of this type, in every collection someone sees. In public, only here."""
    if shelf.public:
        return shelf.items.all()
    shelves = Collection.objects.visible_to(user).filter(type=shelf.type_id).order_by()
    return Item.objects.filter(collection__in=list(shelves.values_list("pk", flat=True)))


def _in_editions(user, shelf):
    """The works in this collection that there is more than one edition of."""
    known = _alongside(user, shelf).exclude(work_key="").order_by().values("work_key")
    twice = known.annotate(times=Count("pk")).filter(times__gt=1)
    return shelf.items.filter(work_key__in=twice.values("work_key")).order_by()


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
        start |= {"type": kind, "name": said(kind.name)}
        if kind not in kinds:
            kinds.append(kind)
    groups = Group.objects.filter(people__user=request.user)
    form = CollectionForm(request.POST or None, initial=start, kinds=kinds, groups=groups)
    if form.is_valid():
        form.instance.owner = request.user
        with transaction.atomic():
            shelf = form.save()
            form.share()
        collecting.turn_on(request.user, shelf.type)
        return redirect("item_find", shelf.pk)
    more = _not_offered(request.user, kinds)
    return render(request, "collection_form.html", {"form": form, "walls": looks.WALLS, "more": more})


def collection_settings(request, pk):
    shelf = _open(request.user, pk, "owner")
    form = CollectionForm(request.POST or None, instance=shelf)
    if form.is_valid():
        form.save()
        messages.success(request, _("Saved."))
        return redirect("collection", pk)
    link = shelf.public_token and request.build_absolute_uri(reverse("public", args=[shelf.public_token]))
    return render(
        request,
        "collection_form.html",
        {"form": form, "shelf": shelf, "walls": looks.WALLS, "share": ShareForm(collection=shelf),
         "roles": Membership.Role.choices, "total": shelf.items.count(), "others": _left_by_others(shelf).count(),
         "public_allowed": siteconfig.enabled("public_links"),
         "public_link": link},
    )  # fmt: skip


def _left_by_others(shelf):
    return shelf.items.exclude(owner=None).exclude(owner=shelf.owner_id)


def _stranded(shelf) -> str:
    """Says when things are left in a collection their owners can't see any more."""
    shelf = Collection.objects.with_people().get(pk=shelf.pk)
    count = _left_by_others(shelf).exclude(owner__in=shelf.roles).count()
    if not count:
        return ""
    return " " + ngettext(
        "%(things)s in it still belongs to someone who can't.",
        "%(things)s in it still belong to someone who can't.",
        count,
    ) % {"things": counted(shelf.type, count)}


@require_POST
def collection_sharing(request, pk):
    shelf = _open(request.user, pk, "owner")
    if member := request.POST.get("member"):
        membership = get_object_or_404(shelf.memberships, pk=member if member.isdecimal() else 0)
        if "remove" in request.POST:
            who = membership.group or membership.user
            membership.delete()
            messages.success(
                request,
                _("%(who)s can't see this collection any more.") % {"who": who} + _stranded(shelf),
            )
        elif request.POST.get("role") in Membership.Role.values:
            membership.role = request.POST["role"]
            membership.save()
            messages.success(request, _("Saved."))
    else:
        form = ShareForm(request.POST, collection=shelf)
        if form.is_valid():
            messages.success(request, _("Shared with %(who)s.") % {"who": form.save(shelf)})
        else:
            messages.error(request, _("Choose who to share with."))
    return redirect("collection_settings", pk)


@require_POST
def collection_public(request, pk):
    """Makes a public link, or stops it for good: the next one is different."""
    shelf = _open(request.user, pk, "owner")
    make = "stop" not in request.POST
    if make and not siteconfig.enabled("public_links"):
        raise PermissionDenied
    shelf.public_token = secrets.token_urlsafe(24) if make else ""
    shelf.save(update_fields=["public_token"])
    messages.success(
        request, _("Anyone with the link can look now.") if make else _("The public link has stopped working.")
    )
    return redirect("collection_settings", pk)


@require_POST
def collection_delete(request, pk):
    shelf = _open(request.user, pk, "owner")
    if request.POST.get("confirm", "").strip() != shelf.name:
        messages.error(request, _("Type the collection's name to remove it."))
        return redirect("collection_settings", pk)
    from . import removing

    removing.put_in_bin(shelf, by=request.user)
    messages.success(
        request, _("%(name)s is in the bin for %(days)s days.") % {"name": shelf.name, "days": removing.KEPT.days}
    )
    return redirect("home")


# ---- adding things


def _owners(shelf, user) -> list:
    """Who this person may say a thing belongs to. None is everyone."""
    people = shelf.people if shelf.role in CHANGES_ALL else [user]
    return [None, *people] if shelf.joint else people


def _adding_for(request, shelf):
    """Whose things this person is adding to a shared collection. Remembered while they work through a pile."""
    key = f"adding-for-{shelf.pk}"
    if "whose" in request.GET:
        request.session[key] = request.GET["whose"]
    if len(shelf.people) == 1:
        return None
    offered = {str(person.pk) if person else "": person for person in _owners(shelf, request.user)}
    return offered.get(request.session.get(key), None if shelf.joint else request.user)


def _adding_to(request, shelf, places: Places):
    """Where the things this person is adding go. Remembered like _adding_for."""
    key = f"adding-to-{shelf.pk}"
    if "where" in request.GET:
        request.session[key] = request.GET["where"]
    return places.get(request.session.get(key))


def _page(request) -> int:
    asked = request.GET.get("page", "")
    return max(1, min(int(asked), 50)) if re.fullmatch(r"\d{1,3}", asked, re.ASCII) else 1


def _words(request) -> lookup.Words:
    """What someone typed about a thing they are looking for."""
    typed = {
        name: request.GET.get(name, "").strip()[:200] for name in ("q", "title", "maker", "publisher", "year", "number")
    }
    year = int(typed["year"]) if re.fullmatch(r"[12]\d{3}", typed["year"], re.ASCII) else None
    return lookup.Words(typed["q"], typed["title"], typed["maker"], typed["publisher"], year, typed["number"])


def _scans(view):
    """Lets the page run the barcode reader, which is WebAssembly, and nothing else that isn't allowed already."""
    return csp_override(settings.SECURE_CSP | {"script-src": [CSP.SELF, CSP.WASM_UNSAFE_EVAL]})(view)


def _box(request, shelf) -> Item | None:
    """The box set this person is filling, if they are."""
    asked = request.POST.get("box") or request.GET.get("box", "")
    if not asked:
        return None
    box = get_object_or_404(shelf.items.filter(box=None), pk=asked if asked.isdecimal() else 0)
    box.collection = shelf
    if not box.can_change(request.user):
        raise PermissionDenied
    return box


def _find_again(pk: int, box: Item | None):
    """Back to where things are added, still to the same box."""
    page = reverse("item_find", args=[pk])
    return redirect(f"{page}?box={box.pk}" if box else page)


@_scans
def item_find(request, pk):
    shelf = _open(request.user, pk, *ADDS)
    if shelf.type.by_hand:
        return redirect("item_new", pk)
    words, page, box = _words(request), _page(request), _box(request, shelf)
    # A barcode nothing was found for stays with the thing when it is then found by name.
    code = identifiers.parse(request.GET.get("code", ""))
    result = None
    if "editions" in request.GET:
        result = lookup.editions(_unsigned(request.GET["editions"]), words, page)
    elif words:
        result = lookup.find(shelf.type.lookup, words, page)
    if result:
        for found in result.candidates if code else []:
            found.identifier = found.identifier or code
        others = _collections(request.user).filter(type=shelf.type_id)
        whose = box.belongs_to if box else _adding_for(request, shelf)
        copies.find(request.user, shelf, others, result.candidates, whose)
        if result.seasons:
            result.seasons = _seasons(result)
            copies.find(request.user, shelf, others, [season["set"] for season in result.seasons], whose)
        for found in result.candidates:
            found.look = looks.of(Item(collection=shelf, title=found.title, maker=found.maker, data=found.data))
    asks = lookup.ASKS.get(shelf.type.lookup, {})
    context = {
        "shelf": shelf, "words": words, "result": result, "code": code, "wall_style": looks.wall_style(shelf.wall),
        "asks": [(name, label, getattr(words, name) or "") for name, label in asks.items()],
        "narrowed": any(getattr(words, name) for name in asks), "box": box,
    }  # fmt: skip
    if result:
        kept = request.GET.copy()
        kept.pop("page", None)
        context["kept"] = kept.urlencode()
        by_hand = {"identifier": result.identifier or code, "title": words.title or words.text, "maker": words.maker}
        if result.identifier:
            by_hand.pop("title")
        elif result.of:
            by_hand |= {"title": result.of.title, "maker": result.of.maker}
        by_hand["box"] = box and box.pk
        context["by_hand"] = urlencode({key: value for key, value in by_hand.items() if value})
    owners = _owners(shelf, request.user) if not box else []
    context |= {"whose": _adding_for(request, shelf), "owners": owners if len(owners) > 1 < len(shelf.people) else []}
    places = Places(request.user)
    context |= {"where": _adding_to(request, shelf, places), "places": [] if box else places}
    if request.headers.get("X-Fragment"):
        return render(request, "_results.html", context)
    recent = shelf.items.filter(added_by=request.user, added_at__gte=timezone.now() - timedelta(hours=12))
    if box:
        recent = box.contents.all()
    context["recent"] = list(recent.order_by("-added_at", "-pk")[:12])
    for item in context["recent"]:
        item.collection = shelf
    boxes.tell(*context["recent"])
    return render(request, "item_find.html", context)


def _seasons(result) -> list[dict]:
    """Each season of a series as a set of its own, to see which ones someone has."""
    return [
        {"set": replace(result.of.with_seasons([str(number)]), year=year), "number": str(number), "year": year}
        for number, year in result.seasons.items()
    ]


def _picked(request) -> lookup.Candidate:
    """The result someone picked, with the seasons they ticked. It is signed, so it is one this server found."""
    found = _unsigned(request.POST.get("candidate", ""))
    if found.show and (ticked := request.POST.getlist("season")):
        try:
            return found.with_seasons(seasons.parse(ticked))
        except seasons.BadSeasons as exc:
            raise Http404 from exc
    return found


def _unsigned(value: str) -> lookup.Candidate:
    try:
        return lookup.Candidate.unsign(value)
    except lookup.BadCandidate as exc:
        raise Http404(_("This result is too old. Search again.")) from exc


def _add_cover(item: Item, found: lookup.Candidate) -> None:
    if fetched := covers.fetch(found.pictures):
        covers.take(item, found.pictures, fetched)
        item.save()


@require_POST
def item_quick_add(request, pk):
    shelf = _open(request.user, pk, *ADDS)
    box, found = _box(request, shelf), lookup.enrich(_picked(request))
    item = _begin(request, shelf, box, Places(request.user))
    details.take(item, found)
    item.save()
    _add_cover(item, found)
    if request.headers.get("X-Fragment"):
        return render(request, "_added.html", {"item": item})
    messages.success(request, _("%(called)s added.") % {"called": item.called})
    return _find_again(pk, box)


def _begin(request, shelf, box: Item | None, places: Places) -> Item:
    """A new thing, where and for whom this person is adding things now."""
    if box:
        return boxes.start(box, by=request.user)
    item = Item(collection=shelf, added_by=request.user, owner=_adding_for(request, shelf))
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
    shelf = _open(request.user, pk, *ADDS)
    places, box = Places(request.user), _box(request, shelf)
    item = _begin(request, shelf, box, places)
    found, picked = None, ""
    if request.POST.get("candidate"):
        chosen = _picked(request)
        picked, found = chosen.signed, lookup.enrich(chosen)
        details.take(item, found)
    copy_of = request.POST.get("copy_of") or request.GET.get("copy_of", "")
    copied = _open_item(request.user, int(copy_of)) if copy_of.isdecimal() and not found else None
    if copied:
        copies.start_like(item, copied, by=request.user)
    saving = request.method == "POST" and "save" in request.POST
    if not saving and not found and not copied:
        item.identifier = identifiers.parse(request.GET.get("identifier", "")) or ""
        for path, longest in (("title", 300), ("maker", 300), ("series", 200), ("series_number", 20)):
            setattr(item, path, request.GET.get(path, "")[:longest])
        if request.GET.get("like", "").isdecimal():
            _start_like(item, _open_item(request.user, int(request.GET["like"])))
    owners = _owners(shelf, request.user)
    before = details.snapshot(item)
    given = (request.POST, request.FILES) if saving else ()
    form = ItemForm(*given, instance=item, shelf=shelf, seen=places, owners=owners)
    if saving and form.is_valid():
        form.put()
        details.save(item, before, by=request.user)
        if copied and not box:
            boxes.copy_contents(item, copied, by=request.user)
        if found:
            _add_cover(item, found)
        elif copied and not form.cleaned_data["cover_file"]:
            copies.copy_cover(item, copied)
        if form.cleaned_data["cover_file"]:
            covers.choose(item, covers.add(item, form.cleaned_data["cover_file"], by=request.user))
            item.save()
        if "another" in request.POST and not box:
            request.session[f"adding-for-{pk}"] = str(item.owner_id or "")
            request.session[f"adding-to-{pk}"] = str(item.place_id or "")
        messages.success(request, _("%(called)s added.") % {"called": item.called})
        return _find_again(pk, box) if "another" in request.POST else redirect("item", item.pk)
    context = {"form": form, "shelf": shelf, "found": found, "candidate": picked, "box": box}
    context["copied"] = copied
    return render(request, "item_form.html", context)


# ---- one thing


def item(request, pk):
    from hoardstuff.lending import views as lending

    thing = _open_item(request.user, pk)
    others = Item.objects.none()
    if thing.maker:
        others = thing.collection.items.filter(maker=thing.maker).exclude(work_key=thing.work_key)
        others = others.order_by("year", "sort_title")
    series = Item.objects.none()
    if thing.series_key:
        series = thing.collection.items.filter(series_key=thing.series_key).order_by(*IN_SERIES)
        others = others.exclude(series_key=thing.series_key)
        series = list(series[:IN_A_BAY])
    others = list(others[:12])
    for other in [*others, *series]:
        other.collection = thing.collection
    boxes.tell(thing, *others, *series)
    can_edit = thing.can_change(request.user)
    Places(request.user).tell(thing)
    borrowing = lending.of_item(request.user, thing)
    private.withhold(request.user, thing)
    values.tell(request.user, thing)
    from hoardstuff.files import views as files
    from hoardstuff.lists import views as lists
    from hoardstuff.tracking import views as tracking
    from hoardstuff.wishes import stores

    from .finding_views import linked
    from .item_views import own_values

    links = linked(thing)

    context = {
        "item": thing, "shelf": thing.collection, "wall_style": looks.wall_style(thing.collection.wall),
        "makers": links["maker"],
        "facts": [{**fact, "linked": links.get(f"data.{fact['key']}")} for fact in thing.details],
        "others": others, "source_name": lookup.source_name(thing.source), "can_edit": can_edit,
        **_series_of(request.user, thing, series), **_same_work(request.user, thing),
        "pictures": list(thing.pictures.all()), "asked_again": can_edit and thing.source in lookup.asked_again(),
        "own_values": own_values(thing) if can_edit else [],
        "could_be_same": _could_be_same(request.user, thing) if can_edit else [],
        "can_add": thing.collection.role in ADDS, "can_price": can_edit and values.can_ask(thing, request.user),
        "market_source": lookup.source_name(thing.market.source) if thing.market else "",
        "contents": _contents(request.user, thing), "box": _box_of(thing),
        "several": len(thing.collection.people) > 1, "targets": _targets(request.user, thing),
        **files.shown(request.user, thing, can_edit=can_edit),
    }  # fmt: skip
    kind = thing.collection.type.lookup
    page, search = stores.at_amazon(thing, kind, thing.amazon, siteconfig.get("amazon_site"))
    context |= {"amazon_page": page, "amazon_search": search}
    context |= borrowing | tracking.shown(request.user, thing) | lists.of_item(request.user, thing)
    return render(request, "item.html", context)


def _series_of(user, thing, items: list[Item]) -> dict:
    """What stands on the shelf of a thing's series, and what is missing there."""
    if not items:
        return {}
    layout = whole_series.lay_out(user, thing.collection, [thing.series_key])[thing.series_key]
    row = layout.on_shelf(thing.collection) if len(items) < IN_A_BAY else items
    return {"series": row if len(row) > 1 else [], "layout": layout}


def _contents(user, thing) -> list[Item]:
    """What is in a box, with what this person said about each."""
    from hoardstuff.tracking.models import Personal

    found = list(thing.contents.order_by("series_place", "year", "sort_title", "pk")) if thing.inside else []
    said = {}
    if user:
        said = {mine.item_id: mine for mine in Personal.objects.filter(user=user, item__in=found)}
    for item in found:
        item.collection = thing.collection
        if item.pk in said:
            said[item.pk].item = item
            item.yours = said[item.pk]
    return found


def _box_of(thing) -> Item | None:
    """The box a thing is in. Whoever sees the one sees the other."""
    if thing.box_id:
        thing.box.collection = thing.collection
    return thing.box


def _same_work(user, thing) -> dict[str, list[Item]]:
    """The other copies of this very edition, and the other editions and formats, in any collection this person can
    see."""
    from hoardstuff.lending import loans
    from hoardstuff.tracking.models import Personal

    shelves = {shelf.pk: shelf for shelf in _collections(user).filter(type=thing.collection.type_id)}
    near = Item.objects.filter(copies.near(thing), collection__in=list(shelves)).exclude(pk=thing.pk)
    near = near.select_related("box")
    found = {"twins": [], "editions": []}
    for other in near.select_related("owner").order_by("year", "pk")[:100]:
        other.collection = shelves[other.collection_id]
        private.withhold(user, other)
        if copies.same(thing, other):
            found["twins"].append(other)
        elif thing.work_key and other.work_key == thing.work_key:
            found["editions"].append(other)
    series = seasons.overview(thing, found["editions"] + found["twins"])
    found = {name: items[:24] for name, items in found.items()}
    said = {mine.item_id: mine for mine in Personal.objects.filter(user=user, item__in=found["twins"])}
    for other in found["twins"]:
        if other.pk in said:
            said[other.pk].item = other
            other.yours = said[other.pk]
    Places(user).tell(*found["twins"])
    loans.tell(user, *found["twins"])
    copies.tell_whose(user, *found["twins"], *found["editions"])
    return {**found, "series_sets": series}


def _could_be_same(user, thing) -> list[Item]:
    """Things by the same maker that aren't known as editions of this one, in case they are."""
    if not thing.maker:
        return []
    others = _alongside(user, thing.collection).filter(maker=thing.maker).exclude(pk=thing.pk)
    return list(others.exclude(work_key=thing.work_key).select_related("collection").order_by("sort_title")[:100])


def _targets(user, thing) -> list[Collection]:
    """Where this person may move a thing: collections of the same type that they add to."""
    if thing.box_id or not thing.can_move(user):
        return []
    same = _collections(user).filter(type=thing.collection.type_id).exclude(pk=thing.collection_id)
    return [shelf for shelf in same if shelf.role_of(user) in ADDS]


@require_POST
def item_move(request, pk):
    thing = _open_item(request.user, pk)
    if not thing.can_move(request.user):
        raise PermissionDenied
    target = next((s for s in _targets(request.user, thing) if str(s.pk) == request.POST.get("to")), None)
    if target is None:
        messages.error(request, _("Choose where to move it."))
        return redirect("item", pk)
    # Its owner goes with it. What was everyone's becomes the mover's where nothing is everyone's.
    thing.owner = thing.belongs_to or (None if target.joint else request.user)
    thing.collection = target
    thing.save()
    messages.success(request, _("%(title)s is in %(name)s now.") % {"title": thing.title, "name": target.name})
    return redirect("item", pk)


def item_edit(request, pk):
    thing = _open_to_change(request.user, pk)
    owners = _owners(thing.collection, request.user)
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
    context = {"form": form, "shelf": thing.collection, "item": thing, "box": _box_of(thing)}
    return render(request, "item_form.html", context)


def item_cover(request, pk, name):
    from .removing import open_removed

    here = Item.objects.filter(pk=pk).exists()
    return _cover(_open_item(request.user, pk) if here else open_removed(request.user, pk), name)


def _cover(thing, name):
    parts = re.fullmatch(r"(\w+)(-[sm])?\.jpg", name)
    if not parts:
        raise Http404
    whole, size = f"{parts[1]}.jpg", parts[2] or ""
    # Someone's other pictures of a thing may show more than its cover, so the public link leaves them out.
    if whole != thing.cover and (thing.collection.public or not thing.pictures.filter(name=whole).exists()):
        raise Http404
    return _picture(whole, size)


def _picture(whole: str, size: str = ""):
    """The file of a picture that whoever asks may see."""
    try:
        picture = default_storage.open(covers.path(whole, size))
    except FileNotFoundError as exc:
        raise Http404 from exc
    # A new picture gets a new name, so a browser can keep this one.
    return FileResponse(
        picture, content_type="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"}
    )


# ---- the public link


def _open_public(token: str) -> Collection:
    if not siteconfig.enabled("public_links"):
        raise Http404
    shelves = Collection.objects.filter(owner__is_active=True).select_related("type", "owner")
    shelf = get_object_or_404(shelves, public_token=token)
    shelf.public, shelf.role = True, None
    return shelf


def _open_public_item(token: str, pk: int) -> Item:
    shelf = _open_public(token)
    thing = get_object_or_404(shelf.items, pk=pk)
    thing.collection = shelf
    return thing


def _unlisted(response):
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@login_not_required
def public(request, token):
    return _unlisted(_collection_page(request, _open_public(token)))


@login_not_required
def public_item(request, token, pk):
    thing = _open_public_item(token, pk)
    context = {
        "item": thing, "shelf": thing.collection, "wall_style": looks.wall_style(thing.collection.wall),
        "source_name": lookup.source_name(thing.source), "facts": thing.details, "box": _box_of(thing),
    }  # fmt: skip
    boxes.tell(thing)
    context["contents"] = _contents(None, thing)
    return _unlisted(render(request, "item.html", context))


@login_not_required
def public_cover(request, token, pk, name):
    return _unlisted(_cover(_open_public_item(token, pk), name))


# ---- types


def types(request):
    families = collecting.managed_families(request.user)
    if request.method == "POST":
        ticked = {family: set(request.POST.getlist(f"family-{family.pk}")) for family in families}
        collecting.choose(request.user, set(request.POST.getlist("mine")), ticked)
        messages.success(request, _("Saved."))
        return redirect("types")
    everything = collecting.types_for(request.user)
    for kind in everything:
        kind.editable = kind.can_edit(request.user)
        kind.families = [(family, kind in family.types.all()) for family in families]
    return render(request, "types.html", {"types": everything, "families": families})


def type_fields(request, pk):
    """What a type keeps, and the fields this person adds to it for their own collections."""
    kind = get_object_or_404(CollectionType, pk=pk)
    personal = PersonalType.objects.filter(user=request.user, type=kind).first()
    form = OwnFieldsForm(request.POST or None, instance=personal or PersonalType(user=request.user, type=kind))
    if form.is_valid():
        form.save()
        messages.success(request, _("Your fields are saved."))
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
        messages.success(request, _("%(name)s saved.") % {"name": kind.name})
        return redirect("types")
    context = {"form": form, "kind": kind, "rows": form.field_rows(), "kinds": TypeForm.KINDS}
    context["in_use"] = bool(pk) and kind.collections(manager="everything").exists()
    return render(request, "type_form.html", context)


@require_POST
def type_delete(request, pk):
    kind = get_object_or_404(CollectionType, pk=pk)
    if not kind.can_edit(request.user):
        raise PermissionDenied
    if kind.collections(manager="everything").exists():
        messages.error(
            request,
            _("%(name)s is used by a collection, perhaps one in the bin, so it can't be deleted.")
            % {"name": kind.name},
        )
        return redirect("type_edit", pk)
    kind.delete()
    messages.success(request, _("%(name)s deleted.") % {"name": kind.name})
    return redirect("types")
