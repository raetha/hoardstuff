"""The addresses that ask the sources, and that add what one of them found. What was found is signed, as on the pages,
so that only something which a source really gave can be added like this."""

from functools import partial

from django.http import Http404, QueryDict
from django.utils.translation import gettext as _

from hoardstuff import lookup
from hoardstuff.inventory import (
    access,
    actions,
    box_actions,
    copies,
    copy_actions,
    identifiers,
    looking_up,
    seasons,
    source_actions,
    tags,
)
from hoardstuff.inventory.models import ADDS, CollectionType
from hoardstuff.inventory.places import Places
from hoardstuff.lookup import everywhere
from hoardstuff.wishes import actions as wishing

from . import shapes, telling
from .doors import Asked, Wrong, door
from .filling import told
from .reading import item as item_told
from .reading import number_of

look_door = partial(door, group="Looking up")  # not shown
NUMBER = {"type": "integer", "minimum": 1}
WORDS = (
    Asked("q", "A barcode or an ISBN, or any words."),
    Asked("title", "Its title, if you know which word is what."),
    Asked("maker", "Who made it."),
    Asked("publisher", "Who brought it out."),
    Asked("year", "When it came out.", NUMBER),
    Asked("number", "Its number in its series or set."),
)


def _wrong(name: str, says: str, status: int = 400) -> Wrong:
    return Wrong(status, "wrong_value", says, fields={name: [says]})


def _what_for(request) -> tuple:
    """The collection to look for, if it is for one, and the type."""
    if ("collection" in request.GET) == ("type" in request.GET):
        raise _wrong("type", _("Send either a collection or a type."))
    shelf = None
    if "collection" in request.GET:
        shelf = access.open_collection(request.user, number_of(request, "collection", 0, 10**18), *ADDS)
    kind = shelf.type if shelf else CollectionType.objects.filter(slug=request.GET["type"]).first()
    if kind is None:
        raise Http404
    if kind.by_hand:
        raise Wrong(400, "no_source", _("No source knows things of this type. Add them by hand."))
    return shelf, kind


def _whose(shelf, user):
    """Whose a thing is that they add, unless they say otherwise."""
    return None if shelf.joint or len(shelf.people) == 1 else user


@look_door("GET", "lookup", gives=shapes.LOOKUP, about="Ask the sources for something, by barcode, ISBN or words.",
           more="Say what it is for with `collection` or `type`. For a collection where you can add things, it also "
           "says what is there already. This asks other services, so it can take some seconds. Ask when someone "
           "wants to know, and not for each letter they type.",
           asks=(Asked("collection", "The number of the collection to add it to.", NUMBER),
                 Asked("type", "Or the key of a type."), *WORDS,
                 Asked("source", "Only ask this one, from `other_sources`."),
                 Asked("editions_of", "The `found` of a result: gives its editions, or the seasons of a series. "
                       "`publisher` and `year` narrow them."),
                 Asked("page", "Which page.", NUMBER | {"default": 1})))  # fmt: skip
def look_up(request):
    shelf, kind = _what_for(request)
    given = QueryDict(mutable=True)
    for name in (one.name for one in WORDS):
        given[name] = request.GET.get(name, "")
    given["page"], given["from"] = request.GET.get("page", "1"), request.GET.get("source", "")
    if "editions_of" in request.GET:
        _opened(request.GET["editions_of"], "editions_of")
        given["editions"] = request.GET["editions_of"]
    _words, result = looking_up.answer(given, kind.lookup)
    if result is None:
        raise _wrong("q", _("Say what to look for."))
    everything = looking_up.all_of(result)
    if shelf:
        others = access.shelves_of(request.user, type=shelf.type_id)
        copies.find(request.user, shelf, others, everything, _whose(shelf, request.user))
    else:
        copies.find_anywhere(request.user, access.shelves_of(request.user), everything)
    return {
        "found": [telling.found(one, of=kind.slug) for one in result.candidates], "page": result.page,
        "more": result.more, "certain": result.certain, "sold_as": result.product,
        "seasons": [{"number": one["number"], "year": one["year"]} for one in result.seasons or ()],
        "other_sources": [{"key": key, "name": name} for key, name in result.others], "problems": result.problems,
    }  # fmt: skip


@look_door("GET", "lookup/barcode", gives=shapes.BARCODE,
           about="Find out what a barcode is on, when nobody said what kind of thing it is.",
           more="For scanning a pile of anything. When one kind is `certain` and has one collection, it can be added "
           "without asking.", asks=(Asked("code", "The barcode or ISBN."),))  # fmt: skip
def look_up_barcode(request):
    user, shelves = request.user, access.shelves_of(request.user)
    code = identifiers.parse(request.GET.get("code", ""))
    if not code:
        raise _wrong("code", _("No product has a code like that."))
    adding = [shelf for shelf in shelves.values() if shelf.role in ADDS]
    meant = everywhere.what_is(code, {shelf.type.lookup for shelf in adding})
    here, issues = tags.with_barcode(code, shelves)
    kinds = []
    for kind in (kind for kind in meant.kinds if kind in meant.results):
        result, fitting = meant.results[kind], [shelf for shelf in adding if shelf.type.lookup == kind]
        copies.find_anywhere(user, shelves, result.candidates)
        best = everywhere.clear(result, kind)
        found = sorted(result.candidates, key=lambda one, best=best: one is not best)
        types = {shelf.type.slug for shelf in fitting}
        kinds.append({
            "found": [telling.found(one, of=types.pop() if len(types) == 1 else "") for one in found[: lookup.PAGE]],
            "collections": [shelf.pk for shelf in fitting], "certain": best is not None,
        })  # fmt: skip
    return {
        "kinds": kinds, "yours": [] if issues else [thing.pk for thing in here],
        "sold_as": meant.product.title if meant.product else "", "problems": meant.problems,
    }  # fmt: skip


# ---- adding what was found


def _opened(signed: str, name: str = "found") -> lookup.Candidate:
    try:
        return lookup.Candidate.unsign(signed)
    except lookup.BadCandidate:
        raise _wrong(name, _("This result is too old. Search again."), 422) from None


def _picked(sent: dict) -> lookup.Candidate:
    found = _opened(sent["found"])
    if not (numbers := sent.get("seasons")):
        return found
    if not found.show:
        raise _wrong("seasons", _("This can't be set here."), 422)
    try:
        return found.with_seasons(seasons.parse(numbers))
    except seasons.BadSeasons as exc:
        raise _wrong("seasons", str(exc), 422) from None


def _many(sent: dict) -> int:
    many = sent.get("copies", 1)
    if not 1 <= many <= copies.MOST:
        raise _wrong("copies", _("Send a number from 1 to %(most)s.") % {"most": copies.MOST}, 422)
    return many


@look_door("POST", "collections/<int:pk>/items/from-lookup", takes=shapes.FROM_LOOKUP, gives=shapes.ITEM_DONE,
           makes=True, about="Add something that was looked up.")  # fmt: skip
def item_add_found(request, pk, sent):
    user = request.user
    shelf = access.open_collection(user, pk, *ADDS)
    found, finish, many = _picked(sent), sent.get("finish", ""), _many(sent)
    if finish and finish not in found.finishes:
        raise _wrong("finish", _("It didn't come like that."), 422)
    whose, place, box = _whose(shelf, user), None, None
    if "owner" in sent:
        owners = {owner and owner.pk: owner for owner in access.owners_for(shelf, user)}
        if sent["owner"] not in owners:
            raise _wrong("owner", _("You can't add things for them here."), 422)
        whose = owners[sent["owner"]]
    if sent.get("place") and not (place := Places(user).get(sent["place"])):
        raise _wrong("place", _("There is no such place."), 422)
    if "box" in sent:
        box = box_actions.open_box(user, sent["box"])
        if box.collection_id != shelf.pk:
            raise Http404
        box.collection = shelf
    there = None if box or sent.get("apart") else copies.counts_with(user, shelf, found, finish, whose)
    did = actions.add_found(
        user, shelf, found, whose=whose, place=place, box=box, finish=finish, many=many, there=there
    )  # fmt: skip
    return {"item": item_told(request, did.thing.pk), **told(did)}


@door("POST", "wish-lists/<int:pk>/wishes/from-lookup", takes=shapes.WISH_FROM_LOOKUP, gives=shapes.WISH_DONE,
      makes=True, group="Wish lists", of="wish-lists",
      about="Put something that was looked up on your wish list.")  # fmt: skip
def wish_add_found(request, pk, sent):
    from .wishing import wish_told

    kind = CollectionType.objects.filter(slug=sent["type"]).first() if "type" in sent else None
    if "type" in sent and (kind is None or kind not in wishing.types_for(request.user)):
        raise _wrong("type", _("There is no such type."), 422)
    return wish_told(request, wishing.add_found(request.user, pk, kind, _picked(sent)))


# ---- copies and box sets


def _with_item(request, did) -> dict:
    return {"item": item_told(request, did.thing.pk), **told(did)}


@door("POST", "items/<int:pk>/copies", takes=shapes.MORE_COPIES, gives=shapes.ITEM_DONE, group="Things",
      about="Count more copies that are just like this one.",
      more="A card with a photo of its own isn't counted: the answer is then another thing.")  # fmt: skip
def copies_add(request, pk, sent):
    return _with_item(request, copy_actions.one_more(request.user, pk, _many(sent)))


@door("POST", "items/<int:pk>/apart", gives=shapes.ITEM_DONE, makes=True, group="Things",
      about="Take one out of several copies, to say how that one differs.",
      more="The answer is the one that stands on its own now.")  # fmt: skip
def copy_apart(request, pk):
    return _with_item(request, copy_actions.apart(request.user, pk))


@door("POST", "items/<int:pk>/join", takes=shapes.OTHER_COPY, gives=shapes.ITEM_DONE, group="Things",
      about="Count another copy together with this one.",
      more="Both have to say the same.")  # fmt: skip
def copy_join(request, pk, sent):
    return _with_item(request, copy_actions.join(request.user, pk, sent["other"]))


@door("POST", "items/<int:pk>/spread", takes=shapes.SPREAD, gives=shapes.ITEM_DONE, group="Things",
      about="Put some of several copies in another place.",
      more="The answer is the thing that those are now.")  # fmt: skip
def copies_spread(request, pk, sent):
    return _with_item(request, copy_actions.spread(request.user, pk, _many(sent), sent["place"]))


@door("POST", "items/<int:pk>/contents", takes=shapes.NUMBERS, gives=shapes.ITEM_DONE, group="Things",
      about="Put things in a box set, out of the same collection.",
      more="They have to be the same person's as the box. What can't go in stays where it is.")  # fmt: skip
def box_fill(request, pk, sent):
    return _with_item(request, box_actions.put_in(request.user, pk, sent["items"]))


@door("DELETE", "items/<int:pk>/box", gives=shapes.ITEM_DONE, group="Things",
      about="Take a thing out of the box set that it is in.")  # fmt: skip
def box_out(request, pk):
    return _with_item(request, box_actions.take_out(request.user, pk))


@look_door("POST", "items/<int:pk>/refresh", gives=shapes.ITEM_DONE, asks_first=True,
           about="Ask the source of a thing again.",
           more="What someone filled in themselves stays. For something without a source it is 404.")  # fmt: skip
def item_refresh(request, pk):
    did = source_actions.refresh(request.user, pk)
    return lambda: {"item": item_told(request, pk), **told(did)}
