"""Scanning things into a place: open a box, then scan one thing after another, and each is in there from then on.

Every scan answers at once, or asks when there is more than one thing it could mean. The page works as a plain form.
With static/scan.js the camera stays open, and only the answer is loaded."""

from dataclasses import dataclass, field

from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _

from hoardstuff.asked import number

from . import boxes, copies, history, identifiers, tags, undoing, whereabouts
from .access import open_item, shelve, shelves_of
from .forms import PlaceForm
from .looking_up import may_scan
from .models import Action, Item, Place, Tag
from .place_actions import open_place
from .places import Places

KEPT = 30  # moves that can be undone


@dataclass
class Answer:
    says: str = ""
    kind: str = "done"  # or "problem", or "ask" when someone has to choose
    things: list = field(default_factory=list)  # to choose from
    place: Place | None = None  # what was scanned, when it is one
    fits: bool = False  # whether that can go inside this one
    unknown: str = ""  # a code that nothing has
    barcode: bool = False


@may_scan
def place_scan(request, pk):
    places, here = open_place(request.user, pk)
    shelves = shelves_of(request.user)
    answer = None
    if request.method == "POST":
        with transaction.atomic():
            answer = _answer(request, places, here, shelves)
    if answer and answer.kind == "done" and "X-Fragment" not in request.headers:
        messages.success(request, answer.says)
        return redirect("place_scan", pk)
    context = {
        "place": here, "around": here.trail[:-1], "answer": answer, "log": _log(request, places, here, shelves),
        "small": any(shelf.type.has.issues for shelf in shelves.values()), "labels": True,
        "longest": Tag.LONGEST,
    }  # fmt: skip
    return render(request, "_moved.html" if "X-Fragment" in request.headers else "place_scan.html", context)


def _answer(request, places: Places, here: Place, shelves: dict) -> Answer:
    asked = request.POST
    if "undo" in asked:
        return _undo(request, places, here, number(asked["undo"]))
    if "inside" in asked:
        return _put_inside(request.user, asked["inside"], here)
    if "item" in asked:
        thing = open_item(request.user, number(asked["item"]))
        return _move(request, places, here, thing, number(asked.get("count")) or thing.copies)
    return _scanned(request, places, here, shelves, asked.get("q", ""))


def _scanned(request, places: Places, here: Place, shelves: dict, text: str) -> Answer:
    code = tags.read(text)[: Tag.LONGEST]
    if not code:
        return Answer(_("Scan or type a code."), "problem")
    spots, things = tags.holders(request.user, code, shelves, places)
    if spots:
        if here in spots:
            return Answer(_("You are putting things in %(place)s already.") % {"place": here}, "problem")
        fits = here not in places.within(spots[0]) and spots[0].parent_id != here.pk
        return Answer(_("%(place)s is a place itself.") % {"place": spots[0].path}, "ask", place=spots[0], fits=fits)
    tagged = bool(things)
    if not things:
        things, _issues = tags.with_barcode(code, shelves)
    if not things:
        says = _("Nothing you can see has the code %(code)s.") % {"code": code}
        return Answer(says, "problem", unknown=code, barcode=bool(identifiers.parse(code)))
    can = [thing for thing in _wholes(things, shelves) if places.can_put_in(thing, here)]
    if not can:
        says = _("%(called)s isn't yours to move.") % {"called": things[0].called}
        return Answer(says, "problem")
    away = [thing for thing in can if thing.place_id != here.pk]
    if not away:
        return Answer(_("%(called)s is in %(place)s already.") % {"called": can[0].called, "place": here}, "problem")
    # A tag on several copies is on the bag they are in.
    if len(away) == 1 and (tagged or away[0].copies == 1 or not places.can_put(away[0])):
        return _move(request, places, here, away[0], away[0].copies)
    places.tell(*away)
    for thing in away:
        thing.can_split = thing.copies > 1 and places.can_put(thing)
    copies.tell_whose(request.user, *away)
    if len(away) > 1:
        return Answer(_("Which one is it?"), "ask", things=away)
    says = _("You have %(copies)s copies of %(called)s there.")
    return Answer(says % {"copies": away[0].copies, "called": away[0].called}, "ask", things=away)


def _wholes(things, shelves: dict) -> list[Item]:
    """The things, each once, and for what is in a box set the box, which goes as one."""
    found = {}
    for thing in things:
        whole = shelve([thing.box], shelves)[0] if thing.box_id else thing
        found[whole.pk] = whole
    return list(found.values())


def _move(request, places: Places, here: Place, thing: Item, count: int) -> Answer:
    if thing.box_id or not places.can_put_in(thing, here):
        return Answer(_("%(called)s isn't yours to move.") % {"called": thing.called}, "problem")
    if thing.place_id == here.pk:
        return Answer(_("%(called)s is in %(place)s already.") % {"called": thing.called, "place": here}, "problem")
    with history.doing(request.user, Action.Kind.PLACE, thing) as done:
        if not places.can_put(thing):
            count = thing.copies  # only who may change it can make two things of it
        places.tell(thing)
        was, shelf = thing.where, thing.collection
        came_from = thing.place_id
        thing = whereabouts.move(thing, count if count > 0 else thing.copies, here, by=request.user)
        thing.collection = shelf
    log = [entry for entry in _entries(request) if entry[0] != thing.pk]
    request.session["moved"] = [[thing.pk, came_from, here.pk, done.action and done.action.pk], *log][:KEPT]
    values = {"called": thing.called, "place": here, "was": was and was.path}
    if was:
        return Answer(_("%(called)s is in %(place)s now. It was in %(was)s.") % values)
    return Answer(_("%(called)s is in %(place)s now.") % values)


def _put_inside(user, inside: str, here: Place) -> Answer:
    """Puts a place in this one, by the rules of its own form."""
    places = Places(user, change=True)  # as they are now
    moved = places.get(inside)
    if moved is None:
        return Answer(_("Scan it again."), "problem")
    holder = str(moved.family_id) if moved.family_id else "me"
    told = {"name": moved.name, "note": moved.note, "parent": here.pk, "holder": holder}
    form = PlaceForm(told, instance=moved, seen=places)
    if not form.is_valid():
        return Answer(" ".join(text for errors in form.errors.values() for text in errors), "problem")
    form.save()
    return Answer(_("%(moved)s is in %(place)s now, with all that is in it.") % {"moved": moved, "place": here})


# ---- what was moved, newest first, in the session: [thing, where it was, where it went, the action it was]


def _entries(request) -> list:
    return [entry for entry in request.session.get("moved", []) if len(entry) == 4]


def _undo(request, places: Places, here: Place, pk: int) -> Answer:
    entry = next((entry for entry in _entries(request) if entry[0] == pk and entry[2] == here.pk), None)
    action = Action.objects.filter(pk=entry[3], by=request.user).first() if entry else None
    if not action:
        return Answer(_("That can't be undone any more."), "problem")
    thing, was = open_item(request.user, pk), places.get(entry[1])
    outcome, _done = undoing.undo(request.user, list(action.changes.select_related("action")), action=action)
    if not outcome.changed:
        return Answer(f"{_("That can't be undone any more.")} {outcome.rest}".strip(), "problem")
    request.session["moved"] = [other for other in _entries(request) if other != entry]
    if was:
        return Answer(_("%(called)s is back in %(was)s.") % {"called": thing.called, "was": was.path})
    return Answer(_("%(called)s has no place again.") % {"called": thing.called})


def _log(request, places: Places, here: Place, shelves: dict) -> list[dict]:
    """What was put in here just now and still is."""
    moved = {entry[0]: entry[1] for entry in _entries(request) if entry[2] == here.pk}
    things = Item.objects.filter(pk__in=list(moved), place=here, collection__in=list(shelves)).select_related("owner")
    known = {thing.pk: thing for thing in shelve(things, shelves)}
    boxes.tell(*known.values())
    return [{"item": known[pk], "was": places.get(was)} for pk, was in moved.items() if pk in known]
