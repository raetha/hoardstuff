"""The addresses that change something. Each calls a function of an app's actions.py, as the pages do, so that the same
checks are made, the same things follow and the same can be undone.

What a program sends is read by the forms of those pages too, with only the parts that it sent. So a form says what can
be put in a part, and here is only what it's called there."""

from django.http import Http404, QueryDict
from django.utils import timezone
from django.utils.translation import gettext as _

from hoardstuff.actions import Did, Refused
from hoardstuff.inventory import access, actions, boxes, history, place_actions, private, removing
from hoardstuff.inventory.forms import ItemForm, PictureForm, PlaceForm
from hoardstuff.inventory.models import ADDS, Item, Place
from hoardstuff.inventory.places import Places
from hoardstuff.tracking import actions as noting
from hoardstuff.tracking.forms import SentForm

from . import reading, shapes, telling
from .doors import Wrong, door

CALLED = {"parent": "inside", "holder": "family", "count": "copies", "keep": "keep_contents", "__all__": ""}


def _called(name: str) -> str:
    """What the API calls a field of a form."""
    return CALLED.get(name, name.replace("data_", "details.", 1))


def _typed(values: dict) -> QueryDict:
    """Values as a form would get them from a browser. A list stays one, since a text in it can have a comma."""
    data = QueryDict(mutable=True)
    for name, value in values.items():
        if isinstance(value, bool):
            value = "on" if value else ""
        data.setlist(name, [value if isinstance(value, list) else "" if value is None else str(value)])
    return data


def _done(work) -> Did:
    """Does it, or says what is wrong with each part, by the names that the program knows."""
    try:
        return work()
    except Refused as no:
        if no.form is None:
            raise
        fields = {_called(name): [str(one) for one in errors] for name, errors in no.form.errors.items()}
        raise Wrong(422, "wrong_value", _("Some of this can't be used."), fields=fields) from None


def _all_there(form, names) -> None:
    """Something that can't be said of this very thing is a mistake, and not left out without a word."""
    if missing := [name for name in names if name not in form.fields]:
        fields = {_called(name): [_("This can't be set here.")] for name in missing}
        raise Wrong(422, "not_here", _("Some of this can't be set here."), fields=fields)


def _same(one, other) -> bool:
    return (one or None) == (other or None) if not (one == 0 or other == 0) else one == other


def _unchanged(sent: dict, was: dict, now: dict) -> None:
    """Whether the parts that are sent are still as the program last saw them, as far as it says what it saw."""
    differ = {
        name: now.get(name)
        for name, old in was.items()
        if name in sent and not _same(now.get(name), old) and not _same(now.get(name), sent[name])
    }
    if differ:
        says = _("Someone changed this since you last saw it.")
        raise Wrong(409, "changed_since", says, fields={name: [says] for name in differ}, now=differ)


def _told(did: Did) -> dict:
    button = history.button(did.done)
    return {"says": did.says, "change": button.pk if button else None}


def _with_item(request, did: Did, **more) -> dict:
    return {"item": reading.item(request, did.thing.pk), **more, **_told(did)}


# ---- things


def _flat(sent: dict) -> dict:
    """With each of the details by a name of its own: "details.pages"."""
    found = {name: value for name, value in sent.items() if name not in ("details", "was", "box")}
    return found | {f"details.{key}": value for key, value in sent.get("details", {}).items()}


def _field(name: str) -> str:
    return name.replace("details.", "data_", 1)


def _now(user, thing) -> dict:
    """What the thing says, by the names that _flat() gives."""
    seen = Places(user)
    seen.tell(thing)
    found = {name: telling.plain(getattr(thing, name)) for name in telling.OPEN}
    if private.knows(thing, user):
        found |= {name: telling.plain(getattr(thing, name)) for name in telling.PRIVATE}
    found |= {f"details.{key}": value for key, value in thing.data.items()}
    whose, where = thing.belongs_to, thing.where
    return found | {"owner": whose and whose.pk, "place": where and where.pk}


KINDS = {"number": (int, float), "list": (list,)}


def _item_form(user, thing, owners, sent: dict) -> ItemForm:
    wrong = {}
    for spec in thing.collection.fields:
        name = f"details.{spec['key']}"
        if sent.get(name) is not None and not isinstance(sent[name], KINDS.get(spec["kind"], (str,))):
            says = {"number": _("Send a number."), "list": _("Send a list of texts.")}
            wrong[name] = [says.get(spec["kind"], _("Send a text."))]
    if wrong:
        raise Wrong(422, "wrong_value", _("Some of this can't be used."), fields=wrong)
    values = {_field(name): value for name, value in sent.items()}
    names = {*values, *(() if thing.pk else ("title",))}
    form = ItemForm(
        _typed(values), instance=thing, shelf=thing.collection, seen=Places(user), owners=owners, only=names
    )  # fmt: skip
    _all_there(form, names)
    return form


@door("POST", "collections/<int:pk>/items", takes=shapes.NEW_ITEM, gives=shapes.ITEM_DONE, makes=True,
      group="Things", about="Add a thing to a collection.",
      more="What its fields are called is in `/collections/{pk}`. It gets a market price by itself, if the server "
      "looks those up.")  # fmt: skip
def item_add(request, pk, sent):
    user, box = request.user, None
    shelf = access.open_collection(user, pk, *ADDS)
    if "box" in sent:
        box = access.open_to_change(user, sent["box"])
        if box.collection_id != shelf.pk or box.box_id:
            raise Http404
        box.collection, item = shelf, boxes.start(box, by=user)
    else:
        item = Item(collection=shelf, added_by=user, owner=None if shelf.joint else user)
    form = _item_form(user, item, access.owners_for(shelf, user), _flat(sent))
    return _with_item(request, _done(lambda: actions.add(user, form, box=box)))


@door("PATCH", "items/<int:pk>", takes=shapes.ITEM_CHANGES, gives=shapes.ITEM_DONE, group="Things",
      about="Change what is said of a thing.",
      more="Send only what changes. An app that makes changes later, such as after it had no connection, sends what it "
      "last saw in `was`.")  # fmt: skip
def item_change(request, pk, sent):
    user, new, was = request.user, _flat(sent), _flat(sent.get("was", {}))

    def fill(thing) -> ItemForm:
        _unchanged(new, was, _now(user, thing))
        return _item_form(user, thing, access.owners_to_pick(thing, user), new)

    return _with_item(request, _done(lambda: actions.edit(user, pk, fill)))


@door("POST", "items/<int:pk>/move", takes=shapes.MOVE, gives=shapes.ITEM_DONE, group="Things",
      about="Move a thing to another collection of the same type.")  # fmt: skip
def item_move(request, pk, sent):
    user = request.user
    return _with_item(request, actions.move(user, pk, sent["collection"], along=sent.get("along", False)))


@door("POST", "items/<int:pk>/place", takes=shapes.thing(place=shapes.NUMBER), gives=shapes.ITEM_DONE, group="Things",
      about="Say that a thing is in a place now.",
      more="In a family, anyone who adds things to a collection can do this, also for what isn't theirs. Its owner can "
      "also change `place` with the rest of it, and empty it.")  # fmt: skip
def item_place(request, pk, sent):
    return _with_item(request, actions.put_in(request.user, pk, sent["place"]))


def _remove(user, pk: int, sent: dict) -> dict:
    values = {name: value for name, value in sent.items() if name not in ("copies", "keep_contents")}
    values |= {"count": sent["copies"]} if "copies" in sent else {}
    values |= {"keep": sent["keep_contents"]} if "keep_contents" in sent else {}

    def fill(thing) -> removing.RemoveForm:
        usual = {"count": thing.copies} | ({} if sent["why"] == removing.BIN else {"on": timezone.localdate()})
        form = removing.RemoveForm(_typed(usual | values), item=thing, user=user)
        _all_there(form, values)
        return form

    did = _done(lambda: actions.remove(user, pk, fill))
    return {"removed": did.thing.pk} | _told(did)


@door("DELETE", "items/<int:pk>", gives=shapes.REMOVED, group="Things", about="Put a thing in the bin.",
      more="It stays there for 30 days, with what is in it when it is a box set.")  # fmt: skip
def item_bin(request, pk):
    return _remove(request.user, pk, {"why": removing.BIN})


@door("POST", "items/<int:pk>/remove", takes=shapes.REMOVAL, gives=shapes.REMOVED, group="Things",
      about="Say that a thing was sold, given away or lost, or put some copies of it in the bin.",
      more="For something that was let go already, this changes what was said of it.")  # fmt: skip
def item_remove(request, pk, sent):
    return _remove(request.user, pk, sent)


@door("POST", "items/<int:pk>/put-back", gives=shapes.DONE, group="Things",
      about="Take a thing out of the bin, or back after it was sold, given away or lost.")  # fmt: skip
def item_put_back(request, pk):
    return _told(actions.put_back(request.user, pk))


@door("PATCH", "items/<int:pk>/yours", takes=shapes.YOURS, gives=shapes.ITEM_DONE, group="Things",
      about="Note how far you are with a thing, and what you think of it.",
      more="Anyone who sees a thing can do this. It changes nothing for others.")  # fmt: skip
def item_note(request, pk, sent):
    new = {name: value for name, value in sent.items() if name != "was"}

    def fill(mine) -> SentForm:
        now = {name: telling.plain(getattr(mine, name)) for name in SentForm.Meta.fields}
        last = {name: mine.last_read.get(name) for name in ("started", "finished")}
        _unchanged(new, sent.get("was", {}), now | last)
        form = SentForm(_typed(last | new), instance=mine, only=new)
        _all_there(form, new)
        return form

    return _with_item(request, _done(lambda: noting.note(request.user, pk, fill)))


# ---- pictures


@door("POST", "items/<int:pk>/pictures", takes=shapes.PICTURE_SENT, as_form=True, gives=shapes.PICTURE_DONE,
      makes=True, group="Things", about="Add a picture to a thing.")  # fmt: skip
def picture_add(request, pk, sent):
    def fill(_thing) -> PictureForm:
        return PictureForm({"caption": sent.get("caption", "")}, request.FILES)

    as_cover = sent.get("cover") == "true"
    did = _done(lambda: actions.add_picture(request.user, pk, fill, as_cover=as_cover))
    return _with_item(request, did, picture=did.beside.name)


@door("PATCH", "items/<int:pk>/pictures/<str:name>", takes=shapes.PICTURE_CHANGE, gives=shapes.ITEM_DONE,
      group="Things", about="Make a picture the cover.")  # fmt: skip
def picture_change(request, pk, name, sent):
    return _with_item(request, actions.choose_cover(request.user, pk, name))


@door("DELETE", "items/<int:pk>/pictures/<str:name>", gives=shapes.ITEM_DONE, group="Things",
      about="Take a picture away.", more="One that came from a source only stops being the cover.")  # fmt: skip
def picture_remove(request, pk, name):
    return _with_item(request, actions.remove_picture(request.user, pk, name))


# ---- undoing


@door("POST", "changes/<int:pk>/undo", gives=shapes.DONE, group="Things",
      about="Undo something, by the `change` that came with it.",
      more="What someone changed again since stays as it is. The `change` that you get now does it again.")  # fmt: skip
def change_undo(request, pk):
    return _told(actions.undo(request.user, pk))


# ---- places


def _place_form(seen: Places, here: Place, sent: dict) -> PlaceForm:
    now = {"name": here.name, "note": here.note, "inside": here.parent_id, "family": here.family_id}
    _unchanged(sent, sent.get("was", {}), now)
    said = now | sent
    values = {"name": said["name"], "note": said["note"], "parent": said["inside"], "holder": said["family"] or "me"}
    return PlaceForm(_typed(values), instance=here, seen=seen)


def _place_told(request, did: Did) -> dict:
    found = next(one for one in reading.places(request)["places"] if one["id"] == did.thing.pk)
    return {"place": found, "says": did.says}


PLACE_DONE = shapes.thing(place=shapes.PLACE, says=shapes.TEXT)


@door("POST", "places", takes=shapes.NEW_PLACE, gives=PLACE_DONE, makes=True, group="Places", about="Add a place.")
def place_add(request, sent):
    return _place_told(
        request, _done(lambda: place_actions.add(request.user, lambda seen: _place_form(seen, Place(), sent)))
    )


@door("PATCH", "places/<int:pk>", takes=shapes.PLACE_CHANGES, gives=PLACE_DONE, group="Places",
      about="Change a place, or put it in another one with all that is in it.")  # fmt: skip
def place_change(request, pk, sent):
    return _place_told(
        request, _done(lambda: place_actions.edit(request.user, pk, lambda seen, here: _place_form(seen, here, sent)))
    )


@door("DELETE", "places/<int:pk>", gives=shapes.thing(says=shapes.TEXT), group="Places", about="Delete a place.",
      more="What was in it is then in the place around it, or nowhere. This can't be undone.")  # fmt: skip
def place_remove(request, pk):
    return {"says": place_actions.delete(request.user, pk).says}
