"""Changing several things at once: the same new details, place, owner or collection for each, or removing them.

Each thing is asked about by itself, with the rules that count on its own page, so ticking something never lets
anyone do more to it. What someone may not change stays as it is, and Outcome says how many did and why.

What is in a box set goes where its box goes (Item.FOLLOWS). So those columns are left alone on a thing in a box,
without a word when its box is among the things too."""

from collections import Counter
from dataclasses import dataclass, field, replace

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop, ngettext

from hoardstuff.lists.keeping import open_lists, removable
from hoardstuff.lists.models import ListEntry, ThingList

from . import additions, details, removing
from .access import move_to, owners_for, shelve, shelves_of, targets_for
from .models import Item
from .places import Places
from .wording import SERIES, said

MOST = 2000  # things in one go. The database is busy for all of it.
# Alike for several things only by mistake, or asked about in another way.
NOT_ASKED = {"title", "identifier", "amazon", "series_number", "owner", "valued_on"}
ANY_MAKER = gettext_noop("Made by")  # for things of several types


def open_all(user, wanted: list[int]) -> list[Item]:
    """The things among these that this person can see, in order. The rest isn't there, as far as they are told."""
    shelves = shelves_of(user)
    found = Item.objects.filter(pk__in=wanted[:MOST], collection__in=list(shelves)).select_related("owner", "box")
    things = shelve(found.prefetch_related("contents").order_by("sort_title", "pk"), shelves)
    here = {thing.pk: thing for thing in things}
    for thing in things:
        if thing.box_id in here:
            thing.box = here[thing.box_id]  # the very same, so that it follows what is about to change
    return things


def open_locked(user, wanted: list[int]) -> list[Item]:
    """The same, for changing them now: nobody else can until the transaction is over."""
    list(Item.objects.select_for_update().filter(pk__in=wanted[:MOST]).order_by("pk").values_list("pk"))
    return sorted(open_all(user, wanted), key=lambda thing: thing.box_id is not None)  # boxes first


# ---- what can be changed


def collections_with(things) -> list:
    return list({thing.collection_id: thing.collection for thing in things}.values())


def alike(shelves) -> list[details.Field]:
    """The details that all these collections keep in the same way, and that several things can share."""
    if not shelves:
        return []
    first, *others = ({field.path: field for field in details.fields_of(shelf)} for shelf in shelves)
    found = []
    for path, one in first.items():
        if path in NOT_ASKED or one.spans or (one.kind == "long" and one.part == "details"):
            continue
        rest = [other.get(path) for other in others]
        if any(other is None or (other.kind, other.options) != (one.kind, one.options) for other in rest):
            continue
        if any(other.label != one.label for other in rest):
            if path not in ("maker", "series"):
                continue
            one = replace(one, label=ANY_MAKER if path == "maker" else SERIES)
        found.append(one)
    return found


def owners_of(shelves, user) -> list:
    """Who all of these may be given to. None is everyone."""
    if not shelves:
        return []
    every = [owners_for(shelf, user) for shelf in shelves]
    found = [person for person in every[0] if all(person in owners for owners in every)]
    return found if any(len(owners) > 1 for owners in every) else []


def targets_of(user, things) -> list:
    """The collections that some of these could move to, when they are all of one type."""
    if len({shelf.type_id for shelf in collections_with(things)}) != 1:
        return []
    found = {}
    asked = set()
    for thing in things:
        if thing.collection_id in asked or thing.box_id or not thing.can_move(user):
            continue
        asked.add(thing.collection_id)
        found |= {shelf.pk: shelf for shelf in targets_for(user, thing)}
        if len(asked) == 2:  # between them they have every collection there is
            break
    return sorted(found.values(), key=lambda shelf: (shelf.name.casefold(), shelf.pk))


# ---- what happened


@dataclass
class Outcome:
    changed: int = 0
    same: int = 0
    kept: Counter = field(default_factory=Counter)  # how many weren't changed, or not wholly, by why

    def note(self, done: bool, why: set) -> None:
        self.changed += done
        self.same += not done and not why
        self.kept.update(why)

    @property
    def rest(self) -> str:
        """What there is to say about the things that weren't changed as asked."""
        says = {
            "theirs": ngettext(
                "%(total)s is someone else's, so it stays as it was.",
                "%(total)s are someone else's, so they stay as they were.",
                self.kept["theirs"],
            ),
            "box": ngettext(
                "%(total)s is in a box set, and stays with it.",
                "%(total)s are in a box set, and stay with it.",
                self.kept["box"],
            ),
            "place": ngettext(
                "%(total)s is somewhere you can't see, and stays there.",
                "%(total)s are somewhere you can't see, and stay there.",
                self.kept["place"],
            ),
            "only place": ngettext(
                "%(total)s is someone else's, so only its place changed.",
                "%(total)s are someone else's, so only their place changed.",
                self.kept["only place"],
            ),
            "family": ngettext(
                "%(total)s is someone else's, so it can only go in one of your family's places.",
                "%(total)s are someone else's, so they can only go in one of your family's places.",
                self.kept["family"],
            ),
            "owner": ngettext(
                "%(total)s can't be given to someone else by you.",
                "%(total)s can't be given to someone else by you.",
                self.kept["owner"],
            ),
        }
        found = [text % {"total": self.kept[why]} for why, text in says.items() if self.kept[why]]
        if self.same:
            found.append(
                ngettext("%(total)s was like that already.", "%(total)s were like that already.", self.same)
                % {"total": self.same}
            )
        return " ".join(found)


# ---- changing them


@dataclass(frozen=True)
class New:
    """What a detail becomes: the *value* itself, or the old one with it added or taken out."""

    field: details.Field
    value: object
    how: str = "set"  # or "add" or "out"

    def after(self, old):
        if self.how == "set":
            return self.value
        if self.field.kind == "long":
            lines = (old or "").splitlines()
            return old if self.value in lines or self.value == old else "\n".join(filter(None, [old, self.value]))
        mine = {value.casefold() for value in self.value}
        if self.how == "out":
            return [value for value in old or [] if value.casefold() not in mine] or None
        there = {value.casefold() for value in old or []}
        return [*(old or []), *(value for value in self.value if value.casefold() not in there)]


@dataclass
class Changes:
    """What to do with each thing. `place` and `owner` only count when `put` and `give` say so, since None means
    no place, and everyone."""

    new: list[New] = field(default_factory=list)
    put: bool = False
    place: object = None
    give: bool = False
    owner: object = None

    def __bool__(self):
        return bool(self.new or self.put or self.give)


@transaction.atomic
def change(user, wanted: list[int], changes: Changes) -> Outcome:
    seen, outcome = Places(user), Outcome()
    things = open_locked(user, wanted)
    here = {thing.pk for thing in things}
    owners = {shelf.pk: owners_for(shelf, user) for shelf in collections_with(things)}
    for thing in things:
        if not thing.can_change(user):
            outcome.note(*_only_put(seen, thing, changes, by=user))
            continue
        before, why = details.snapshot(thing), set()
        done, follows = False, thing.box_id is not None
        can_put = seen.can_put(thing)
        for new in changes.new:
            if follows and new.field.path in Item.FOLLOWS:
                why.add("box")
                continue
            old = details.read(thing, new.field.path)
            if (value := new.after(old)) != old:
                _write(thing, new.field.path, value)
                done = True
        if follows and (changes.put or changes.give):
            why.add("box")
        else:
            if changes.put and not can_put or changes.put and not changes.place and seen.hides(thing):
                why.add("place")
            elif changes.put and thing.place_id != (changes.place and changes.place.pk):
                thing.place, done = changes.place, True
            if changes.give and thing.belongs_to != changes.owner:
                allowed = owners[thing.collection_id]
                if thing.belongs_to in allowed and changes.owner in allowed:
                    thing.owner, done = changes.owner, True
                else:
                    why.add("owner")
        if thing.box_id in here:
            why.discard("box")
            if not done and not why:
                continue  # it went along with its box, which is counted
        if done:
            details.save(thing, before, by=user)
        outcome.note(done, why)
    return outcome


def _only_put(seen: Places, thing, changes: Changes, *, by) -> tuple[bool, set]:
    """Puts a thing that isn't this person's to change where they say it is, if they may say that."""
    if not changes.put or not seen.can_tell(thing):
        return False, {"theirs"}
    if thing.box_id:
        return False, {"box"}
    if not seen.can_put_in(thing, changes.place):
        return False, {"family"}
    more = changes.new or changes.give
    if thing.place_id == changes.place.pk:
        return False, {"theirs"} if more else set()
    before = details.snapshot(thing)
    thing.place = changes.place
    details.save(thing, before, by=by)
    return True, {"only place"} if more else set()


def _write(thing, path: str, value) -> None:
    details.write(thing, path, value)
    if path == "signed" and not value:
        thing.signed_by = ""  # or save() would call it signed again
    elif path == "value":
        thing.valued_on = timezone.localdate() if value is not None else None


@transaction.atomic
def move(user, wanted: list[int], number: str):
    """Moves things to a collection. Returns it with what happened, or None when it isn't one they can move to."""
    things, outcome = open_locked(user, wanted), Outcome()
    target = next((shelf for shelf in targets_of(user, things) if str(shelf.pk) == number), None)
    if target is None:
        return None, outcome
    here = {thing.pk for thing in things}
    going = [
        thing for thing in things if thing.collection_id != target.pk and not thing.box_id and thing.can_move(user)
    ]
    for thing in going:  # with what goes with them
        for one in additions.that_go_along(thing, user, among=here):
            if one.pk not in here and one.can_move(user):
                here.add(one.pk)
                things.append(one)
    for thing in things:
        if thing.box_id in here:
            continue  # it goes along
        if thing.collection_id == target.pk:
            outcome.note(False, set())
        elif not thing.can_move(user):
            outcome.note(False, {"theirs"})
        elif thing.box_id:
            outcome.note(False, {"box"})
        else:
            move_to(thing, target, by=user)
            outcome.note(True, set())
    return target, outcome


@transaction.atomic
def remove(user, wanted: list[int], why: str, *, on=None, to: str = "") -> Outcome:
    """Puts things in the bin, or marks them as sold, given away or lost, all copies of them."""
    things, outcome = open_locked(user, wanted), Outcome()
    here = {thing.pk for thing in things if thing.can_change(user)}
    for thing in things:
        if thing.box_id in here:
            continue  # it goes along, and comes back with its box
        if thing.pk not in here:
            outcome.note(False, {"theirs"})
            continue
        if why == removing.BIN:
            removing.put_in_bin(thing, by=user)
        else:
            removing.let_go(thing, why, on=on, to=to)
        outcome.note(True, set())
    return outcome


# ---- what only this person has: their lists, and how far they are


def lists_with(user, things) -> dict:
    """The lists that this person can take some of these out of, by number."""
    there = removable(user, *things).values_list("list_id", flat=True).order_by().distinct()
    known = {one.pk: one for one in open_lists(user)}
    rest = [pk for pk in there if pk not in known]  # one that they could add to once
    known |= {one.pk: one for one in ThingList.objects.visible_to(user).filter(pk__in=rest)}
    return {str(pk): known[pk] for pk in known if pk in there}


def take_out(user, found, things) -> int:
    """Takes things out of a list, as far as this person may, and says how many."""
    # The numbers first: MariaDB can't delete by a condition that reads the same table.
    entries = list(removable(user, *things).filter(list=found).values_list("pk", flat=True))
    return ListEntry.objects.filter(pk__in=entries).delete()[0]


def say_how_far(user, things, status: str) -> int:
    """Notes the same on each thing about how far this person is with it. Returns how many that changed."""
    from hoardstuff.tracking.models import Personal

    known = {mine.item_id: mine for mine in Personal.objects.filter(user=user, item__in=[t.pk for t in things])}
    changed = 0
    for thing in things:
        mine = known.get(thing.pk) or Personal(user=user, item=thing)
        if mine.status != status:
            mine.status = status
            mine.save()
            changed += 1
    return changed


# ---- what they have now


def now(things, one: details.Field, *, most: int = 3) -> str:
    """The values that things have, the most common first: "Paperback (8), Hardcover (3), nothing (1)"."""
    if one.kind == "tick":
        counts = Counter(_("Yes") if details.read(thing, one.path) else _("No") for thing in things)
    elif one.kind == "list":
        counts = Counter(value for thing in things for value in details.read(thing, one.path) or [None])
    elif one.path == "condition":
        counts = Counter(thing.get_condition_display() or None for thing in things)
    else:
        counts = Counter(one.shown(details.read(thing, one.path)) or None for thing in things)
    return in_words(counts, most)


def in_words(counts: Counter, most: int = 3) -> str:
    if set(counts) <= {None}:
        return ""
    shown = [
        _("%(value)s (%(total)s)") % {"value": _("nothing") if value is None else value, "total": total}
        for value, total in counts.most_common(most)
    ]
    if (left := len(counts) - most) > 0:
        shown.append(_("%(left)s more") % {"left": left})
    return ", ".join(shown)


def label(one: details.Field) -> str:
    return said(one.label) + (f" ({said(one.unit)})" if one.unit else "")
