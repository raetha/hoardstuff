"""What changed, and undoing it: the history of one thing, what people did lately, and one of those actions."""

from types import SimpleNamespace
from urllib.parse import urlsplit

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Count, Exists, Min, OuterRef, Q, prefetch_related_objects
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import Resolver404, resolve
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from hoardstuff import asked, clock, extras, lookup, siteconfig
from hoardstuff.lists.models import ThingList
from hoardstuff.wishes.models import Wish

from . import additions, belongings, details, history, place_undoing, spines, undoing
from .access import open_to_change, shelves_of
from .models import CHANGES_ALL, JOINED, Action, Item, ItemChange, Place
from .places import Places
from .wording import said

SHOWN = 100  # things of one action
PER_PAGE = 30
OF = {"loans": Action.Kind.LOAN, "wish-lists": Action.Kind.WISHES}  # what isn't shown while that is off


class _Rows:
    """Turns what history.py kept into what a page shows, for one person."""

    def __init__(self, user, shelves: dict, changes):
        self.user, self.shelves, self.places = user, shelves, Places(user)
        self.currency = siteconfig.get("currency")
        self._fields, self._rows = {}, {}
        people, boxes = set(), set()
        for change in changes:
            people.update(change.values.get("owner", ()))
            boxes.update(change.values.get("box", ()), *change.values.get("goes_with", ()))
        self._people = get_user_model().objects.in_bulk(people - {None})
        found = Item.everything.filter(pk__in=boxes - {None}, collection__in=list(shelves))
        self._boxes = {thing.pk: thing.called for thing in found}

    def _known(self, shelf) -> dict:
        if shelf.pk not in self._fields:
            fields = [*details.fields_of(shelf), details.COVER, details.PLACE]
            self._fields[shelf.pk] = {field.path: field for field in fields}
        return self._fields[shelf.pk]

    def _label(self, thing, path: str) -> str:
        names = {
            "collection": _("Collection"), "box": _("In the box set"), "same_as": _("Which work it is"),
            "made": _("Added"), "apart": _("Copies"), "joined": _("Copies"),
            "removed": _("Removed"), "picture": _("Picture"),
            "goes_with": _("Goes with"), "spine": _("Its spine on the shelf"), "files": _("Files"),
            "tags": _("Codes on it"), "loans": _("Loans"), "asked": _("Asked to borrow it"),
        }  # fmt: skip
        if path in names:
            return names[path]
        # Someone else's own fields don't show after a thing has moved, so they don't show here either.
        field = self._known(thing.collection).get(path)
        return said(field.label) if field else ""

    def _said(self, thing, path: str, value) -> str:
        match path:
            case "collection":
                return str(self.shelves.get(value) or _("One that you can't see"))
            case "owner":
                if value:
                    return str(self._people.get(value) or _("Someone who has left"))
                return _("Everyone's") if thing.collection.joint else str(thing.collection.owner)
            case "place":
                place = self.places.get(value)
                return place.path if place else _("Somewhere you can't see") if value else ""
            case "box":
                return self._boxes.get(value) or _("One that isn't there any more") if value else ""
            case "goes_with":
                return ", ".join(sorted(self._boxes.get(pk) or _("One that you can't see") for pk in value))
            case "same_as":
                if not value:
                    return _("As its title and maker say")
                return _("On its own") if value.startswith("apart|") else _("Chosen by hand")
            case "made":
                return (_("A copy set apart from the others") if value else _("New here")) if value is not None else ""
            case "spine":
                if not value:
                    return _("Drawn")
                return _("A picture") if value["name"] else _("Drawn, as someone chose")
            case "files" | "tags" | "loans" | "asked":
                return belongings.KINDS[path].said(value)
            case "joined":
                return _("Another copy is counted with it") if value else _("On its own")
            case "apart":
                return _("Some were set apart, as a thing of their own") if value else ""
            case "removed":
                return self._gone(value) if value else ""
            case "condition":
                return str(Item.Condition(value).label) if value else ""
            case "signed":
                return _("Yes") if value else _("No")
            case "price" | "value":
                return f"{self.currency}{value}" if value is not None else ""
            case "acquired_on" | "valued_on":
                return clock.day(value) if value else ""
        return self._known(thing.collection)[path].shown(value)

    def _there(self, path: str, thing) -> dict:
        """The files, codes or loans that it has now."""
        if (path, thing.pk) not in self._rows:
            self._rows[path, thing.pk] = belongings.KINDS[path].read([thing.pk]).get(thing.pk, {})
        return self._rows[path, thing.pk]

    def _gone(self, value: dict) -> str:
        found = [_("In the bin")] if "bin" in value else []
        if how := value.get("how"):
            found.append(str(Item.Gone(how).label))
            found += [value["to"]] if value.get("to") else []
            found += [clock.day(value["on"])] if value.get("on") else []
            found += [f"{self.currency}{value['got']}"] if value.get("got") else []
        return ", ".join(found)

    def of(self, thing, change, hidden=()) -> list[dict]:
        """Each detail that changed, with the value before and after."""
        now, rows = history.state_of(thing) | {"spine": spines.state_of(thing)}, []
        hidden = {*hidden, *belongings.off()}
        pictures = {picture.name for picture in thing.pictures.all()}
        final = bool(change.action and change.action.final)
        here = not (thing.binned_at or thing.gone)
        for path, (old, new) in change.values.items():
            if path in hidden or not (label := self._label(thing, path)):
                continue
            belongs = belongings.KINDS.get(path)
            if belongs and not belongs.may(self.user, thing):
                continue
            if path in ("cover", "picture"):
                went, came = ([name for name in history.names(side) if name in pictures] for side in (old, new))
                row = {"picture": True, "old": went, "new": came}
                is_now = thing.cover or None if path == "cover" else new if came else None
            else:
                row = {"old": self._said(thing, path, old), "new": self._said(thing, path, new)}
                if path == "goes_with":
                    now[path] = additions.bases(thing)
                if belongs:
                    there = self._there(path, thing)
                    now[path] = new if any(there.get(key) == new.get(key) for key in {**old, **new}) else None
                is_now = (
                    now[path]
                    if path in now
                    else None
                    if path in ("made", "apart", "joined")
                    else details.read(thing, path)
                )
            row |= {"path": path, "label": label, "still": is_now == new and (here or path == "removed")}
            alone = (
                not belongs
                and "joined" not in change.values
                and path not in ("made", "apart", "removed", "picture", "spine")
                and here
                and not final
            )
            row["can_restore"] = alone and is_now != old and (path != "cover" or old is None or bool(row["old"]))
            if path in ("made", "apart", "joined"):
                row["still"] = here
            rows.append(row)
        change.can_undo = not final and any(row["still"] for row in rows)
        # The history has a button for each detail, which is enough when there is one.
        change.has_button = change.can_undo and (len(rows) > 1 or not rows[0]["can_restore"])
        return rows


def _tell(request, outcome, done, single: bool) -> None:
    if not outcome.changed:
        messages.error(request, f"{_('Nothing changed.')} {outcome.rest}".strip())
        return
    again = done and done.kind == Action.Kind.REDO
    text = _("Done again.") if again else _("Undone.")
    if not single and again:
        text = ngettext("%(total)s thing changed again.", "%(total)s things changed again.", outcome.changed)
        text %= {"total": outcome.changed}
    elif not single:
        text = ngettext("%(total)s thing is as it was.", "%(total)s things are as they were.", outcome.changed)
        text %= {"total": outcome.changed}
    history.tell(request, f"{text} {outcome.rest if outcome.kept else ''}".strip(), done)


# ---- one thing


def item_history(request, pk):
    thing = open_to_change(request.user, pk)
    shelves = shelves_of(request.user)
    changes = list(thing.changes.select_related("by", "action"))
    hidden, rows = undoing.hidden(request.user, thing, changes, shelves), _Rows(request.user, shelves, changes)
    shown = [
        {"change": change, "rows": found, "source": lookup.source_name(change.source)}
        for change in changes
        if (found := rows.of(thing, change, hidden.get(change.pk, ())))
    ]
    context = {"item": thing, "shelf": thing.collection, "changes": shown, "kept": history.kept_for()}
    return render(request, "item_history.html", context)


@require_POST
def item_restore(request, pk):
    """Undoes a change to one thing, or puts back what a single detail was before it, whatever it is now."""
    thing = open_to_change(request.user, pk)
    change = get_object_or_404(thing.changes.select_related("action"), pk=asked.number(request.POST.get("change")))
    path = request.POST.get("path", "")
    if path and path not in change.values:
        raise Http404
    whole = change.action if not path and change.action and change.action.changes.count() == 1 else None
    if whole and not whole.can_undo:
        whole = None
    outcome, done = undoing.undo(request.user, [change], action=whole, only=path, force=bool(path))
    _tell(request, outcome, done, True)
    return redirect(_back(request, "item_history", pk))


# ---- what people did


def _within(user, shelves: dict) -> Q:
    """The changes of others that this person could undo: to things that they may change."""
    managed = [shelf.pk for shelf in shelves.values() if shelf.role in CHANGES_ALL]
    joint = [shelf.pk for shelf in shelves.values() if shelf.joint and shelf.role == "member"]
    return (
        Q(item__collection__in=managed)
        | Q(item__owner=user, item__collection__in=list(shelves))
        | Q(item__owner=None, item__added_by=user, item__collection__in=joint)
    )


def _reach(user, shelves: dict) -> Q:
    mine = Q(action__by=user, item__collection__in=list(shelves))
    return (mine | _within(user, shelves)) & ~Q(item__gone=JOINED)


def _others(user, shelves: dict) -> set[int]:
    """Everyone who may have changed something that this person can change too."""
    return {person.pk for shelf in shelves.values() for person in (shelf.owner, *shelf.roles)} - {user.pk}


def changes(request):
    user, shelves = request.user, shelves_of(request.user)
    others, mine = _others(user, shelves), request.GET.get("whose") == "mine"
    there = ItemChange.objects.filter(action=OuterRef("pk")).exclude(item__gone=JOINED).order_by()
    found = Q(by=user) & (Q(also__isnull=False) | Exists(there.filter(item__collection__in=list(shelves))))
    if others and not mine:
        found |= Q(by__in=others) & Exists(there.filter(_within(user, shelves)))
    off = [kind for key, kind in OF.items() if not extras.is_on(key)]
    page = asked.page_of(request, Action.objects.filter(found).exclude(kind__in=off).select_related("by"), PER_PAGE)
    rows = ItemChange.objects.filter(_reach(user, shelves), action__in=[action.pk for action in page]).order_by()
    counts = {row["action"]: row for row in rows.values("action").annotate(total=Count("pk"), first=Min("item"))}
    things = Item.everything.in_bulk([row["first"] for row in counts.values()])
    for action in page:
        row = counts.get(action.pk, {"total": 0})
        action.thing = things.get(row.get("first"))
        action.more = 0 if action.kind == Action.Kind.APART else row["total"] - 1
        action.beside = len(_beside_things(action)) if action.by_id == user.pk and not action.thing else 0
        action.wishes = _wishes(action) if action.beside else []
        action.places = _places(action) if action.beside else []
    context = {
        "page": page, "days": (age := history.kept_for()) and age.days, "others": bool(others), "mine": mine,
        "kept": asked.kept(request, "page"),
    }  # fmt: skip
    return render(request, "changes.html", context)


def _wishes(action) -> list[Wish]:
    """The things on wish lists that it was about, which only whoever did it is shown."""
    numbers = [int(pk) for pk in (action.also or {}).get("wishes", {})]
    if not numbers or not extras.is_on("wish-lists"):
        return []
    found = list(Wish.everything.filter(pk__in=numbers).select_related("list"))
    for wish in found:
        values = action.also["wishes"][str(wish.pk)]
        wish.was_put, wish.was_removed = (values.get("here") == pair for pair in ([False, True], [True, False]))
        wish.was_got = "got" in values and values["got"][1] is not None
        wish.was_back = "got" in values and values["got"][1] is None
    return found


def _places(action) -> list[dict]:
    """The places that it was about, in the same way."""
    kept = (action.also or {}).get("places")
    return place_undoing.told(action.by, kept) if kept else []


def _beside_things(action) -> set[str]:
    also = action.also or {}
    found = {pk for rows in (*also.get("lists", {}).values(), also.get("yours", {})) for pk in rows}
    return found | {f"{name}-{pk}" for name in ("wishes", "places") for pk in also.get(name, {})}


def _open(request, pk):
    """An action with what this person may see of it."""
    shelves = shelves_of(request.user)
    action = get_object_or_404(Action.objects.select_related("by"), pk=pk)
    rows = action.changes.filter(_reach(request.user, shelves)).select_related("by", "action").order_by("pk")
    if not rows.exists() and not (action.by == request.user and action.also):
        raise Http404
    return action, rows, shelves


def change(request, pk):
    """One action, thing by thing."""
    user, (action, rows, shelves) = request.user, _open(request, pk)
    total = rows.count()
    shown = list(rows[:SHOWN])
    things = undoing.open_things(user, shown, shelves)
    prefetch_related_objects(list(things.values()), "pictures")
    said_of = _Rows(user, shelves, shown)
    unseen = undoing.hidden_in(user, things, shown, shelves)
    found = []
    for one in shown:
        thing = things[one.item_id]
        found.append({"thing": thing, "change": one, "rows": said_of.of(thing, one, unseen.get(one.pk, ()))})
        one.can_undo = one.can_undo and total > 1 and not undoing.parted(one)
        one.can_undo = one.can_undo and undoing.may(user, said_of.places, thing, one.values)
        thing.has_page = not (thing.binned_at or thing.gone)
    context = {"action": action, "found": found, "total": total, "more": total - len(shown)}
    if action.by == user and action.also:
        context |= _said_beside(action.also) | {"wishes": _wishes(action), "places": _places(action)}
    return render(request, "change.html", context)


def _said_beside(also: dict) -> dict:
    names = ThingList.objects.in_bulk([int(pk) for pk in also.get("lists", {})])
    lists = [
        SimpleNamespace(name=names[int(pk)], put=sum(new is not None for _old, new in rows.values()),
                        out=sum(new is None for _old, new in rows.values()))
        for pk, rows in also.get("lists", {}).items() if int(pk) in names
    ]  # fmt: skip
    return {"lists": lists, "yours": len(also.get("yours", {}))}


@require_POST
def undo_one(request, pk):
    """Undoes an action for one of its things only."""
    _action, rows, _shelves = _open(request, pk)
    one = get_object_or_404(rows, pk=asked.number(request.POST.get("change")))
    outcome, done = undoing.undo(request.user, [one])
    _tell(request, outcome, done, True)
    return redirect(_back(request, "change", pk))


@require_POST
def undo(request, pk):
    action, rows, _shelves = _open(request, pk)
    if not action.can_undo:
        messages.error(
            request, _("That can't be undone.") if action.final else _("That was undone already.")
        )  # fmt: skip
        return redirect(_back(request, "changes"))
    everything = list(action.changes.select_related("action"))
    outcome, done = undoing.undo(request.user, everything, action=action)
    _tell(request, outcome, done, len(everything) < 2 and len(_beside_things(action)) < 2)
    return redirect(_back(request, "changes"))


def _back(request, *usual):
    """The page someone was on, unless it was about something that isn't there now."""
    there = request.headers.get("Referer", "")
    if not url_has_allowed_host_and_scheme(there, {request.get_host()}, require_https=request.is_secure()):
        return redirect(*usual).url
    parts = urlsplit(there)
    try:
        page = resolve(parts.path)
    except Resolver404:
        return redirect(*usual).url
    if parts.path.startswith("/items/"):
        thing = Item.everything.filter(pk=page.kwargs.get("pk")).first()
        if not thing:
            return redirect("changes").url
        if thing.binned_at or thing.gone:
            return redirect("collection", thing.collection_id).url
    if parts.path.startswith("/places/") and "pk" in page.kwargs:
        if not Place.objects.filter(pk=page.kwargs["pk"]).exists():
            return redirect("places").url
    return parts.path + (f"?{parts.query}" if parts.query else "")
