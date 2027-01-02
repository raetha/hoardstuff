"""Undoing what history.py kept: everything that someone did in one go, one thing of it, or one detail.

Undoing is a change like any other. Each thing is asked about by itself, with the rules that count on its own page,
so nobody can undo what they couldn't also do by hand. What was changed again since stays as it is, unless someone
picks that very detail. And undoing is an action itself, so that it can be undone too."""

from contextlib import suppress
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import batched

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q, prefetch_related_objects
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from hoardstuff.seeing import keeping

from . import additions, belongings, boxes, copies, covers, details, history, place_undoing, removing, several, spines
from .access import owners_for, shelve, shelves_of
from .models import ADDS, CHANGES_ALL, JOINED, Action, Item, ItemChange, Picture, Place
from .places import Places

DAYS, MONEY = ("acquired_on", "valued_on"), ("price", "value")
PRIVATE = {"acquired_on", "store", "price", "value", "valued_on", "notes", "removed", "files", "tags", "loans", "asked"}


class Outcome(several.Outcome):
    @property
    def rest(self) -> str:
        says = {
            "since": ngettext(
                "%(total)s was changed again since, and stays as it is now.",
                "%(total)s were changed again since, and stay as they are now.",
                self.kept["since"],
            ),
            "removed": ngettext(
                "%(total)s was removed since. Put it back first.",
                "%(total)s were removed since. Put them back first.",
                self.kept["removed"],
            ),
            "collection": ngettext(
                "%(total)s can't go back to its collection, since you can't add to that.",
                "%(total)s can't go back to their collection, since you can't add to that.",
                self.kept["collection"],
            ),
            "whole": ngettext(
                "%(total)s can't go back in its box.", "%(total)s can't go back in their box.", self.kept["whole"]
            ),
            "parted": ngettext(
                "%(total)s can't be set apart again, since that was too long ago.",
                "%(total)s can't be set apart again, since that was too long ago.",
                self.kept["parted"],
            ),
            "file": ngettext(
                "%(total)s can't have its file back: it is gone for good, or there are too many.",
                "%(total)s can't have their files back: they are gone for good, or there are too many.",
                self.kept["file"],
            ),
            "tag": ngettext(
                "%(total)s can't have its code back, since that is on something else now.",
                "%(total)s can't have their codes back, since those are on something else now.",
                self.kept["tag"],
            ),
            "lent": ngettext(
                "%(total)s is lent to someone else now.", "%(total)s are lent to someone else now.", self.kept["lent"]
            ),
            "borrower": ngettext(
                "%(total)s was lent to someone who has no account any more.",
                "%(total)s were lent to someone who has no account any more.",
                self.kept["borrower"],
            ),
            "wish": ngettext(
                "%(total)s is gone from its wish list for good.",
                "%(total)s are gone from their wish list for good.",
                self.kept["wish"],
            ),
            "no_place": ngettext(
                "%(total)s place is gone, or isn't yours to change any more.",
                "%(total)s places are gone, or aren't yours to change any more.",
                self.kept["no_place"],
            ),
            "same_place": ngettext(
                "%(total)s place can't go back, since another one there has its name now.",
                "%(total)s places can't go back, since others there have their names now.",
                self.kept["same_place"],
            ),
            "filled": ngettext(
                "%(total)s place stays, since there is something in it now.",
                "%(total)s places stay, since there is something in them now.",
                self.kept["filled"],
            ),
            "picture": ngettext(
                "%(total)s has a picture that is gone for good.",
                "%(total)s have a picture that is gone for good.",
                self.kept["picture"],
            ),
            "apart": ngettext(
                "%(total)s can't be counted together again, since the copies differ now.",
                "%(total)s can't be counted together again, since the copies differ now.",
                self.kept["apart"],
            ),
        }
        found = [text % {"total": self.kept[why]} for why, text in says.items() if self.kept[why]]
        return " ".join(filter(None, (super().rest, *found)))


# ---- who may see what


def _knew(user, shelf, owner_id) -> bool:
    """Whether someone may know what was noted about a thing while it was in this collection and this person's."""
    if shelf is None:
        return owner_id == user.pk
    if shelf.role in CHANGES_ALL:
        return True
    if owner_id is None and shelf.joint:
        return shelf.role in ADDS
    return (owner_id or shelf.owner_id) == user.pk


def hidden(user, thing, changes, shelves) -> dict[int, set]:
    """What this person may not see of a thing's changes, by the number of each: what it cost and what was noted before
    it came to them. *changes* are all of them, from new to old."""
    where, whose, found = thing.collection_id, thing.owner_id, {}
    own = {field.path for field in details.fields_of(thing.collection) if field.private}
    for change in changes:
        after = _knew(user, shelves.get(where), whose)
        where = change.values.get("collection", [where])[0]
        whose = change.values.get("owner", [whose])[0]
        if change.by_id != user.pk and not (after and _knew(user, shelves.get(where), whose)):
            found[change.pk] = (PRIVATE | own) & set(change.values)
    return found


def hidden_in(user, things: dict, changes, shelves) -> dict[int, set]:
    """The same for what someone else did to many things. Only what came after it counts."""
    if not changes or all(change.by_id == user.pk for change in changes):
        return {}
    later, first = {}, min(change.pk for change in changes)
    for some in batched(things, history.AT_A_TIME, strict=False):
        for change in ItemChange.objects.filter(item__in=some, pk__gte=first).order_by("-pk"):
            later.setdefault(change.item_id, []).append(change)
    found = {}
    for pk, rows in later.items():
        found |= hidden(user, things[pk], rows, shelves)
    return found


# ---- undoing


def open_things(user, changes, shelves) -> dict[int, Item]:
    """The things of these changes that someone sees, also what was removed, by number."""
    found = {}
    for some in batched({change.item_id for change in changes}, history.AT_A_TIME, strict=False):
        rows = Item.everything.filter(pk__in=some, collection__in=list(shelves)).select_related("owner", "box")
        found |= {thing.pk: thing for thing in shelve(rows, shelves)}
    for thing in found.values():
        thing.box = found.get(thing.box_id, thing.box)  # the very same, so that it follows what is about to change
        if thing.box and thing.box.collection_id in shelves:  # not always this thing's: it may have moved without it
            thing.box.collection = shelves[thing.box.collection_id]
    return found


def may(user, places: Places, thing: Item, values: dict) -> bool:
    """Whether someone could change all this by hand. In a family, others may say where a thing is, and only that."""
    return thing.can_change(user) or set(values) == {"place"} and places.can_tell(thing)


@dataclass
class _Undoing:
    user: object
    shelves: dict
    places: Places
    force: bool  # also what was changed again since

    def one(self, thing: Item, values: dict) -> tuple[bool, set]:
        """Puts back the old one of each of these [old, new], and says whether that did anything, and why not."""
        known = belongings.KINDS
        its_own = may(self.user, self.places, thing, {path: pair for path, pair in values.items() if path not in known})
        allowed = {
            path: pair
            for path, pair in values.items()
            if (known[path].may(self.user, thing) if path in known else its_own)
        }
        if not allowed and (values or not its_own):
            return False, {"theirs"}
        values = allowed
        why, was = set(), history.state_of(thing)
        described = {field.path for field in details.fields_of(thing.collection) if field.described} | {"cover"}
        todo = {}
        for path, (old, new) in values.items():
            if path in described:
                now = details.read(thing, path)
            elif path in was:
                now = was[path]
            else:
                continue
            if now == old:
                continue
            if now != new and not self.force:
                why.add("since")
                continue
            todo[path] = old
        if (thing.binned_at or thing.gone) and "removed" not in todo:
            return False, why | (
                {"removed"} if todo or ({"picture", "goes_with", "spine", *known} & set(values)) else set()
            )
        can_tell, moves = self.places.can_tell(thing), thing.can_move(self.user)
        done = False
        if "removed" in todo:
            removing.as_it_was(thing, todo.pop("removed"), by=self.user)
            done = True
        before = details.snapshot(thing)
        if "picture" in values:
            done |= self._picture(thing, *values["picture"], why)
        if "goes_with" in values:
            done |= self._goes_with(thing, *values["goes_with"], why)
        written = [self._box(thing, todo, why), self._shelf(thing, todo, moves, why)]
        written.append(self._place(thing, todo, can_tell, why))
        for path, old in todo.items():
            if path in ("box", "collection", "owner", "place"):
                continue
            if thing.box_id and path == "copies":
                why.add("box")
                continue
            written.append(self._detail(thing, path, old, why))
        if any(written) or done and before != details.snapshot(thing):
            details.save(thing, before, by=self.user)
            done = True
        if "spine" in values:
            done |= self._spine(thing, *values["spine"], why)
        for path in known:
            if path in values:
                done |= self.rows(thing, path, *values[path], why)
        return done, why

    def _spine(self, thing, old, new, why) -> bool:
        now = spines.state_of(thing)
        if now == old:
            return False
        if now != new and not self.force:
            why.add("since")
        elif spines.as_it_was(thing, old):
            return True
        else:
            why.add("picture")
        return False

    def rows(self, thing, path: str, old: dict, new: dict, why) -> bool:
        """Its files, codes or loans. Each row is asked about by itself."""
        kind, done = belongings.KINDS[path], False
        history.watch_rows(path, thing)
        now = kind.read([thing.pk]).get(thing.pk, {})
        # What came goes first, so that what went has room again.
        for key in sorted({**old, **new}, key=lambda key: key in old):
            is_now, was = now.get(key), old.get(key)
            if is_now == was or path == "asked" and is_now is None:  # whoever asked doesn't any more
                continue
            if is_now != new.get(key):
                why.add("since")
            elif reason := kind.put_back(self.user, thing, key, was):
                why.add(reason)
            else:
                done = True
        return done

    def _picture(self, thing, old, new, why) -> bool:
        done = False
        for picture in thing.pictures.filter(name__in=history.names(new)):
            covers.drop(thing, picture)
            done = True
        for name in history.names(old):
            if Picture.everything.filter(item=thing, name=name).exclude(dropped_at=None).update(dropped_at=None):
                history.note(thing, "picture", None, name)
                done = True
            elif not thing.pictures.filter(name=name).exists():
                why.add("picture")
        if done:
            keeping.settle([thing.pk])
        return done

    def _goes_with(self, thing, old, new, why) -> bool:
        now = additions.bases(thing)
        if now == old:
            return False
        if now != new and not self.force:
            why.add("since")
            return False
        others = {*old} ^ {*new}
        others = Item.objects.filter(pk__in=others, collection__in=list(self.shelves)).select_related(
            "collection__type"
        )
        with additions.by_hand(thing):
            for base in others:
                if base.pk in new:
                    additions.part(thing, base)
                elif not additions.join(thing, base):
                    why.add("since")
        if (after := additions.bases(thing)) != old:
            why.add("since")
        return after != now

    def _box(self, thing, todo, why) -> bool:
        if "box" not in todo:
            return False
        if todo["box"] is None:
            thing.box = None
            return True
        box = Item.objects.filter(pk=todo["box"], collection=thing.collection_id).select_related("owner").first()
        if box:
            box.collection = thing.collection
        if not box or not boxes.can_go_in(box, thing, self.user):
            why.add("whole")
            return False
        thing.box = box
        return True

    def _shelf(self, thing, todo, moves: bool, why) -> bool:
        """Its collection and whose it is, which go together."""
        if not {"collection", "owner"} & set(todo):
            return False
        if thing.box_id:
            why.add("box")
            return False
        whose, done = thing.belongs_to, False
        if "collection" in todo:
            shelf = self.shelves.get(todo["collection"])
            if not shelf or not moves or shelf.role not in ADDS or shelf.type_id != thing.collection.type_id:
                why.add("collection" if moves else "owner")
                return False
            thing.collection, thing.owner, done = shelf, whose or (None if shelf.joint else self.user), True
        if "owner" in todo:
            shelf, old = thing.collection, todo["owner"]
            owner = old and get_user_model().objects.filter(pk=old).first()
            before, after = whose, owner or (None if shelf.joint else shelf.owner)
            allowed = owners_for(shelf, self.user)
            if (old and not owner) or before != after and not (before in allowed and after in allowed):
                why.add("owner")
            else:
                thing.owner, done = owner, True
        return done

    def _place(self, thing, todo, can_tell: bool, why) -> bool:
        if "place" not in todo:
            return False
        if thing.box_id:
            why.add("box")
            return False
        place = self.places.get(todo["place"])
        # Who said where it is may also take that back when it had no place.
        if not can_tell or todo["place"] and not (place and self.places.can_put_in(thing, place)):
            why.add("place")
            return False
        thing.place = place
        return True

    def _detail(self, thing, path: str, old, why) -> bool:
        if path != "copies" and details.read(thing, path) == old:
            return False
        if path == "cover":
            picture = thing.pictures.filter(name=old).first() if old else None
            if old and not picture:
                why.add("picture")
                return False
            covers.choose(thing, picture)
        else:
            if old is not None and path in DAYS:
                old = date.fromisoformat(old)
            elif old is not None and path in MONEY:
                old = Decimal(old)
            details.write(thing, path, old)
        return True

    def together(self, item: Item | None, apart: Item, values: dict) -> tuple[bool, set]:
        """Counts a copy with the ones that it was set apart from again."""
        if not item or not item.can_change(self.user) or not apart.can_change(self.user):
            return False, {"theirs"}
        more = {"place": apart.place_id, "rows": {path: values[path] for path in belongings.KINDS if path in values}}
        if "removed" in values:
            more["removed"] = values["removed"][1]
            if history.state_of(apart)["removed"] != values["removed"][1]:
                return False, {"since"}
            removing.as_it_was(apart, None, by=self.user)
        if apart.binned_at or apart.gone or item.binned_at or item.gone:
            return False, {"removed"}
        if apart.place_id != item.place_id and apart.place_id == values["made"][1]["place"]:
            if not self.places.can_put(apart) or not self.places.can_put(item):
                return False, {"place"}
            apart.place = item.place
            apart.save()
        for path in belongings.KINDS:
            if path in values:  # what it got since it was set apart isn't for the others
                self.rows(apart, path, *values[path], set())
        if not copies.may_join(item, apart, self.user) or copies.join(item, apart, by=self.user, **more):
            return False, {"apart"}
        return True, set()

    def joined(self, thing, values: dict) -> tuple[bool, set]:
        """Another copy was counted with it, or that was undone. Does the opposite, all of it or nothing."""
        was, moved = values["joined"]
        if not thing.can_change(self.user):
            return False, {"theirs"}
        if thing.binned_at or thing.gone:
            return False, {"removed"}
        if moved is None:
            other = Item.everything.filter(pk=was["other"]).select_related("owner").first()
            if other is None or other.collection_id != thing.collection_id:
                return False, {"apart"}
            other.collection = thing.collection
            history.watch(other)
            made = {"made": [None, {"place": was.get("place", -1)}], **was.get("rows", {})}
            if was.get("removed") or other.binned_at or other.gone:
                made["removed"] = [None, was.get("removed")]
            return self.together(thing, other, made)
        if thing.box_id:
            return False, {"box"}
        other = Item.joined.filter(pk=moved["other"]).first()
        if other is None:
            return False, {"parted"}
        if other.copies >= thing.copies:
            return False, {"since"}
        # First what was put together from both, while this one still has the other's pictures.
        rest = {path: pair for path, pair in values.items() if path not in ("joined", "copies", "price", "value")}
        why = self.one(thing, rest)[1] if rest else set()
        for name in ("price", "value"):
            old, new = values.get(name, (None, None))
            now, theirs = getattr(thing, name), getattr(other, name)
            if name in values and history.plain(now) == new:
                setattr(thing, name, None if old is None else Decimal(old))
            elif now is not None and theirs is not None:  # it was changed since, and is for all of them
                setattr(thing, name, max(now - theirs, Decimal(0)))
        thing.edited = sorted({*moved["edited"], *(path for path in thing.edited if path not in rest)})
        other = copies.part(thing, moved)
        # What was done to some copies of a count: undoing that joined them, and this does it again.
        for path, (old, new) in moved.get("rows", {}).items():
            self.rows(other, path, new, old, why)
        if (place := self.places.get(moved.get("place"))) and place.pk != other.place_id:
            other.place = place
            other.save()
        if moved.get("removed"):
            removing.as_it_was(other, moved["removed"], by=self.user)
        return True, why


class NotAll(Exception):
    """Leaves everything as it is."""


def undo(user, changes, *, action: Action | None = None, only: str = "", force: bool = False):
    """Undoes these changes, which are all of an *action* or some, or *only* one detail of them. Returns what happened,
    and the action that this was."""
    changes = [change for change in changes if not (change.action and change.action.final)]
    copies_of = next((one.action for one in changes if parted(one)), None)
    if copies_of:  # both sides or neither
        action, changes = copies_of, list(copies_of.changes.select_related("action"))
    outcome = Outcome()
    again = action and action.kind == Action.Kind.UNDO
    with history.doing(user, Action.Kind.REDO if again else Action.Kind.UNDO) as doing:
        if action:
            action = Action.objects.select_for_update().get(pk=action.pk)
            if not action.can_undo:
                return outcome, None
        shelves = shelves_of(user)
        its_boxes = {box for change in changes for box in change.values.get("box", ()) if box}
        doing.watch({*its_boxes, *(change.item_id for change in changes)})  # which also holds them for us
        things = open_things(user, changes, shelves)
        if not any("box" in change.values for change in changes):  # or a box would miss what goes back in it
            prefetch_related_objects(list(things.values()), "contents")
        total, changes = len(changes), [change for change in changes if change.item_id in things]
        unseen = hidden_in(user, things, changes, shelves)
        work = _Undoing(user, shelves, Places(user), force)
        mine = action.also if action and action.also and action.by_id == user.pk and not only else {}
        off = _codes_off(user, mine.get("places", {}), doing.beside)
        if copies_of:
            _together(work, things, changes, outcome)
        else:
            _apart_from_new(work, things, changes, unseen, only, outcome)
        if mine:
            _beside(user, mine, shelves, doing.beside, outcome)
            changed = place_undoing.undo(user, mine.get("places", {}), off, doing.beside, outcome)
            outcome.changed = max(outcome.changed, len(changed))
        whole = action and not only and outcome.changed and total == action.changes.count()
        # What only someone else can undo is still there for them.
        if whole and (action.by_id == user.pk or len(changes) == total and not outcome.kept["theirs"]):
            _mark(action)
    done = doing.action
    if done and whole:
        done.undoes = action
        done.save(update_fields=["undoes"])
    return outcome, done


def _codes_off(user, kept: dict, beside: history.Beside) -> dict[int, set]:
    beside.watch_places(*Place.objects.filter(pk__in=[int(pk) for pk in kept]))
    return place_undoing.take_codes_off(user, kept)


def parted(change) -> bool:
    """Whether it is about copies that were set apart from others."""
    return "apart" in change.values or bool(change.values.get("made", (None, None))[1])


def _mark(action: Action) -> None:
    """Says that it is undone. What it undid counts again, what that undid doesn't, and so on back to the change that
    all of them are about."""
    pk, at = action.pk, timezone.now()
    while pk:
        Action.objects.filter(pk=pk).update(undone_at=at)
        pk = Action.objects.values_list("undoes", flat=True).get(pk=pk)
        at = None if at else timezone.now()


def _together(work: _Undoing, things: dict, changes, outcome: Outcome) -> None:
    for change in changes:
        if "made" in change.values:
            with suppress(NotAll), transaction.atomic():
                item = things.get(change.values["made"][1]["of"])
                done, why = work.together(item, things[change.item_id], change.values)
                outcome.note(done, why)
                if not done:
                    raise NotAll


def _apart_from_new(work: _Undoing, things: dict, changes, unseen: dict, only: str, outcome: Outcome) -> None:
    new, back = [], []
    # Boxes first, as what is in them follows.
    for change in sorted(changes, key=lambda change: things[change.item_id].box_id is not None):
        thing = things[change.item_id]
        if "made" in change.values:
            if only:
                continue
            if thing.binned_at:
                outcome.note(False, set())
            elif not thing.can_change(work.user):
                outcome.note(False, {"theirs"})
            else:
                new.append(thing)
                outcome.note(True, set())
            continue
        if "joined" in change.values:
            if only:
                outcome.note(False, set())
                continue
            with suppress(NotAll), transaction.atomic():
                done, why = work.joined(thing, change.values)
                outcome.note(done, why)
                if not done:
                    raise NotAll
            continue
        if not thing.box_id and _only_binned(change.values) and thing.can_change(work.user):
            if history.state_of(thing)["removed"] == change.values["removed"][1]:
                back.append(thing)
                outcome.note(True, set())
                continue
        left_out = unseen.get(change.pk, set()) | belongings.off()
        values = {path: pair for path, pair in change.values.items() if path not in left_out}
        outcome.note(*work.one(thing, {only: values[only]} if only and only in values else {} if only else values))
    removing.put_all_in_bin(new, by=work.user)
    removing.take_all_out(back)


def _only_binned(values: dict) -> bool:
    return set(values) == {"removed"} and values["removed"][0] is None and set(values["removed"][1]) == {"bin"}


def _beside(user, also: dict, shelves, beside: history.Beside, outcome: Outcome) -> None:
    """What this person did in lists, and noted for themselves."""
    from hoardstuff.lists.keeping import put, removable
    from hoardstuff.lists.models import ListEntry, ThingList
    from hoardstuff.tracking.models import Personal

    seen, changed = {}, set()
    wanted = {int(pk) for rows in (*also.get("lists", {}).values(), also.get("yours", {})) for pk in rows}
    for some in batched(wanted, history.AT_A_TIME, strict=False):
        seen |= Item.objects.filter(collection__in=list(shelves)).in_bulk(some)
    lists = ThingList.objects.in_bulk([int(pk) for pk in also.get("lists", {})])
    can_add = set(ThingList.objects.open_to(user).filter(pk__in=lists).values_list("pk", flat=True))
    for number, rows in also.get("lists", {}).items():
        if not (found := lists.get(int(number))):
            continue
        beside.watch_list(found, [int(pk) for pk in rows])
        put_in = [int(pk) for pk, (old, _new) in rows.items() if not old]
        entries = list(removable(user, *put_in).filter(list=found).values_list("pk", "item_id"))
        ListEntry.objects.filter(pk__in=[pk for pk, _item in entries]).delete()
        changed |= {item for _pk, item in entries}
        back = {int(pk): old for pk, (old, _new) in rows.items() if old and int(pk) in seen}
        if back and found.pk in can_add:
            there = set(found.entries.filter(item__in=back).values_list("item_id", flat=True))
            put(found, [pk for pk in back if pk not in there], by=user)
            for pk, (_by, at) in back.items():
                if pk not in there:  # where it was in the list
                    found.entries.filter(item=pk).update(added_at=parse_datetime(at))
                    changed.add(pk)
    if "wishes" in also:
        from hoardstuff.wishes import undoing as wishes

        beside.watch_wishes(*wishes.of(user, also["wishes"]))
        changed |= {("wish", pk) for pk in wishes.undo(user, also["wishes"], outcome)}
    yours = {int(pk): pair for pk, pair in also.get("yours", {}).items() if int(pk) in seen}
    beside.watch_yours([seen[pk] for pk in yours])
    known = {mine.item_id: mine for mine in Personal.objects.filter(user=user, item__in=yours)}
    for pk, (old, new) in yours.items():
        mine = known.get(pk) or Personal(user=user, item=seen[pk])
        for name in {*old, *new}:
            field = Personal._meta.get_field(name)
            if (history.plain(getattr(mine, name)) or None) != new.get(name):
                continue
            setattr(mine, name, field.to_python(old[name]) if name in old else field.get_default())
            changed.add(pk)
        mine.save()
    outcome.changed = max(outcome.changed, len(changed))


# ---- what people did, and who may undo it


def within(user, shelves: dict) -> Q:
    """The changes of others that this person could undo: to things that they may change."""
    managed = [shelf.pk for shelf in shelves.values() if shelf.role in CHANGES_ALL]
    joint = [shelf.pk for shelf in shelves.values() if shelf.joint and shelf.role == "member"]
    return (
        Q(item__collection__in=managed)
        | Q(item__owner=user, item__collection__in=list(shelves))
        | Q(item__owner=None, item__added_by=user, item__collection__in=joint)
    )


def reach(user, shelves: dict) -> Q:
    mine = Q(action__by=user, item__collection__in=list(shelves))
    return (mine | within(user, shelves)) & ~Q(item__gone=JOINED)


def beside(action) -> set[str]:
    also = action.also or {}
    found = {pk for rows in (*also.get("lists", {}).values(), also.get("yours", {})) for pk in rows}
    return found | {f"{name}-{pk}" for name in ("wishes", "places") for pk in also.get(name, {})}


def open_action(user, pk: int):
    """An action with what this person may see of it."""
    shelves = shelves_of(user)
    action = get_object_or_404(Action.objects.select_related("by"), pk=pk)
    rows = action.changes.filter(reach(user, shelves)).select_related("by", "action").order_by("pk")
    if not rows.exists() and not (action.by == user and action.also):
        raise Http404
    return action, rows, shelves


def says(outcome: Outcome, done: Action | None, single: bool) -> str:
    """What undoing came to. *single* is for what was about one thing."""
    if not outcome.changed:
        return f"{_('Nothing changed.')} {outcome.rest}".strip()
    again = done and done.kind == Action.Kind.REDO
    text = _("Done again.") if again else _("Undone.")
    if not single and again:
        text = ngettext("%(total)s thing changed again.", "%(total)s things changed again.", outcome.changed)
        text %= {"total": outcome.changed}
    elif not single:
        text = ngettext("%(total)s thing is as it was.", "%(total)s things are as they were.", outcome.changed)
        text %= {"total": outcome.changed}
    return f"{text} {outcome.rest if outcome.kept else ''}".strip()
