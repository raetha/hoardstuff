"""What changed about places, and undoing it. Only for whoever did it: history.Beside keeps it, since a place's name
and note are for fewer people than the things in it.

A place that was deleted is gone for good, as a row. What is kept of it is enough to make it again with the same
number and the same code, so that a printed label still opens it, and to put back what was moved out of it."""

from django.db.models import Q

from hoardstuff.bundles.models import Bundle
from hoardstuff.groups.models import Group
from hoardstuff.together import held

from . import tags
from .access import shelves_of
from .models import HERE, Item, Place
from .places import BETWEEN, Places, move, take_away


def states(numbers) -> dict[int, dict]:
    """What these places say now, by number. The caller holds them."""
    return {
        place.pk: {
            "name": place.name, "note": place.note, "code": place.code,
            "spot": [place.parent_id, place.user_id, place.family_id],
            "codes": sorted(tag.code for tag in place.tags.all()),
        }
        for place in Place.objects.filter(pk__in=list(numbers)).prefetch_related("tags")
    }  # fmt: skip


def changes(before: dict, after: dict, moved: dict, again: set) -> dict[str, dict]:
    """{place: {path: [old, new]}}. One that is new or gone only has `whole`, with all there is to say about it: of
    one that is gone also the numbers of what was moved out of it."""
    found = {}
    for pk, old in before.items():
        new = after.get(pk)
        if old is None:
            if new:
                found[str(pk)] = {"whole": [None, new | {"again": pk in again}]}
        elif new is None:
            found[str(pk)] = {"whole": [old | moved.get(pk, {}), None]}
        elif differ := {path: [old[path], new[path]] for path in old if old[path] != new[path]}:
            found[str(pk)] = differ
    return found


def told(user, kept: dict) -> list[dict]:
    """What to show of these changes: what each place is called, what happened to it, and how many things it moved.
    Nothing of a place that this person may not see now."""
    places, found = Places(user), []
    for number, values in kept.items():
        place, (old, new) = places.get(number), values.get("whole", (None, None))
        if old:
            around = places.get(old["spot"][0])
            if not place and not _holder(user, old["spot"]):
                continue
            path = place.path if place else BETWEEN.join([*([around.path] if around else []), old["name"]])
            things = Item.objects.filter(pk__in=old.get("things", []), collection__in=list(shelves_of(user)))
            found.append({"path": path, "what": "deleted", "things": things.count()})
        elif new and (place or _holder(user, new["spot"])):
            found.append({"path": place.path if place else new["name"], "what": "added"})
        elif place:
            found.append({"path": place.path, "what": "changed"})
    return found


def _holder(user, spot) -> object | None:
    """Whose it was, if that is still this person or a family they are in."""
    _parent, person, family = spot
    if family:
        return Group.objects.filter(pk=family, kind=Group.Kind.FAMILY, people__user=user).first()
    return user if person == user.pk else None


# ---- undoing


def take_codes_off(user, kept: dict) -> dict[int, set]:
    """The first half, for codes that were put on a place, so that what they were on before can have them again. Says
    which it took off each."""
    places, off = Places(user), {}
    for number, values in kept.items():
        if "codes" in values and (place := places.get(number)):
            old, new = values["codes"]
            gone = place.tags.filter(code__in=set(new) - set(old))
            off[place.pk] = {tag.code for tag in gone}
            gone.delete()
    return off


def undo(user, kept: dict, off: dict, beside, outcome) -> set[int]:
    """Puts back what these changes were before, and says which places that changed. Why not goes in the outcome.
    *off* is what take_codes_off took."""
    done = set()
    for number, values in kept.items():
        pk, places = int(number), Places(user, change=True)
        place = places.get(pk)
        if "whole" in values:
            old, new = values["whole"]
            why = _delete(places, place, new, beside) if new else _make(user, places, pk, old, beside, outcome)
            reasons = {why} if why else set()
            if not why:
                done.add(pk)
        elif place:
            changed, reasons = _change(user, places, place, values, off.get(pk, set()))
            if changed:
                done.add(pk)
        else:
            reasons = {"no_place"}
        outcome.kept.update(reasons)
    return done


def _taken(name: str, parent: Place | None, whose: dict, but: int | None = None) -> bool:
    """Whether another place there has this name."""
    return Place.objects.filter(parent=parent, name__iexact=name, **whose).exclude(pk=but).exists()


def _delete(places: Places, place: Place | None, was: dict, beside) -> str:
    """One that was added goes, unless something was put in it since. One that came back goes as it did before."""
    if not place:
        return "no_place"
    if not places.can_delete(place):
        return "filled"
    filled = place.places.exists() or place.bundles.exists() or Item.everything.filter(place=place).exists()
    if filled and not was.get("again"):
        return "filled"
    beside.watch_places(place)
    beside.took_away(place.pk, take_away(place))
    return ""


def _make(user, places: Places, pk: int, was: dict, beside, outcome) -> str:
    """Makes one that was deleted again, and puts back what is still where it went."""
    around = places.get(was["spot"][0])
    holder = (around.family or around.user) if around else _holder(user, was["spot"])
    if not holder:
        return "no_place"
    place = Place(pk=pk, name=was["name"], note=was["note"], code=was["code"], parent=around, **Place.held_by(holder))
    things, inside, bundles = (was.get(name, []) for name in ("things", "inside", "bundles"))
    if (things or inside or bundles) and not places.manages(place):
        return "no_place"
    if Place.objects.filter(Q(pk=pk) | Q(code=was["code"])).exists() or _taken(place.name, around, place.whose):
        return "same_place"
    place.save(force_insert=True)
    beside.made_place(place, again=bool(things or inside or bundles))
    went = was["spot"][0]
    _fill(user, place, went, things, outcome)
    Place.objects.filter(pk__in=inside, parent=went, **place.whose).update(parent=place)
    Bundle.objects.filter(pk__in=bundles, place=went).update(place=place)
    for code in was["codes"]:
        outcome.kept["tag"] += not _put_on(user, place, code)
    return ""


def _fill(user, place: Place, went: int | None, things: list[int], outcome) -> None:
    """Puts things back in it that are still where its deleting put them. As that did, it takes all along, also what
    others keep there. What is in a box is where its box is."""
    rows = Item._base_manager.filter(pk__in=things)  # also copies that are counted with others, which may come back
    still = list(held(rows.filter(place=went).order_by("pk")).values_list("pk", "box"))
    follow = set(rows.filter(**HERE).exclude(box=None).values_list("pk", flat=True))
    back = [pk for pk, _box in still if pk not in follow]
    Item._base_manager.filter(Q(pk__in=back) | Q(box__in=back, **HERE)).update(place=place)
    left = Item.objects.filter(pk__in=things, collection__in=list(shelves_of(user))).exclude(place=place)
    outcome.kept["since"] += left.count()


def _put_on(user, place: Place, code: str) -> bool:
    try:
        tags.put_on(user, place, code)
    except tags.BadTag:
        return False
    return True


def _change(user, places: Places, place: Place, values: dict, was_on: set) -> tuple[bool, set]:
    now, why, todo = states([place.pk])[place.pk], set(), {}
    for path in ("name", "note", "spot"):
        if path not in values or now[path] == values[path][0]:
            continue
        if now[path] == values[path][1]:
            todo[path] = values[path][0]
        else:
            why.add("since")
    around, holder = place.parent, place.family or place.user
    if "spot" in todo:
        around = places.get(todo["spot"][0])
        holder = (around.family or around.user) if around else _holder(user, todo["spot"])
        lost = not holder or todo["spot"][0] and not around or around in places.within(place)
        if lost or place.whose != Place.held_by(holder) and not places.manages(place):
            return False, {"no_place"}
    if todo:
        name = todo.get("name", place.name)
        if _taken(name, around, Place.held_by(holder), place.pk):
            return False, {"same_place"}
        place.name, place.note = name, todo.get("note", place.note)
        move(place, around, holder)
        place.save()
    done = bool(todo)
    if "codes" in values:
        old, new = map(set, values["codes"])
        done = done or bool((new - old) & was_on)
        for code in sorted(old - new - set(now["codes"])):
            if _put_on(user, place, code):
                done = True
            else:
                why.add("tag")
    return done, why
