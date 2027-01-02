"""What people did, kept for a while so that it can be undone.

    with history.doing(person, Action.Kind.EDIT, thing) as done:
        ...                                     # change it, in any way
    history.tell(request, _("Saved."), done)    # with a button to undo it

doing() reads the things before and after, and keeps what is different. So nothing that changes a thing has to say
what it did, and none of it can be forgotten. Only what a thing is, its details, comes from details.save(), which
also writes that outside of doing(), for what a source changes by itself.

Until it is over nobody else can change these things, and what others did since they were opened is in them: see
together.py. So a thing is only changed inside it, and a form about one is filled in there too.

What changed is kept by path, as in details.py, with a few more: `collection`, `box`, `same_as`, and these.

    made       it was added. [None, {}], or {"of": …, "place": …} for a copy that was set apart from another
    apart      the number of the copy that was set apart from it
    joined     another copy was counted with it: {"other": its number, and the numbers of the rows that moved}. Some of
               that is about other people, so it is never shown or exported
    removed    None while someone has it, or how it went and when it was put in the bin
    picture    [taken away, added]: the name of a picture, or a list when it is more than one. Read it with names()
    goes_with  the numbers of what it belongs with, when someone said so by hand: see additions.py
    spine      None for a drawn one, or what spines.state_of() says

Files, codes and loans are in tables of their own. They are only read for what may change them, which says so with
watch_rows(). belongings.py has what is kept of them, by the names in its KINDS.

undoing.py does the opposite."""

import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import reduce
from itertools import batched, chain
from operator import or_
from types import SimpleNamespace

from django import template
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from hoardstuff import jobs, siteconfig, together

from . import belongings
from .models import Action, Item, ItemChange, OldPicture, Picture

register = template.Library()  # settings.py makes its filter known to every template
DROPPED_FOR = timedelta(days=30)  # as long as what is in the bin
AT_A_TIME = 500
USUAL_DAYS = 365

# What is noted about a copy, and where it is. By path, and the column when that has another name.
COPY = {
    "collection": "collection_id", "owner": "owner_id", "place": "place_id", "box": "box_id", "same_as": "same_as",
    "condition": "condition", "copies": "copies", "signed": "signed", "signed_by": "signed_by",
    "acquired_on": "acquired_on", "store": "store", "price": "price", "value": "value", "valued_on": "valued_on",
    "notes": "notes",
}  # fmt: skip
GONE = {"how": "gone", "on": "gone_on", "to": "gone_to", "got": "gone_for", "bin": "binned_at"}
FOLLOWS = ("collection", "owner", "place", "copies", "removed")  # what a thing in a box does because its box does

_now: ContextVar[Doing | None] = ContextVar("doing", default=None)


def plain(value):
    if isinstance(value, Decimal):
        return f"{value:f}"
    if isinstance(value, date | datetime):
        return value.isoformat()
    return None if value == "" else value


def state_of(item: Item) -> dict:
    """What a thing's columns say, by path, as it is kept."""
    removed = {name: plain(said) for name, column in GONE.items() if (said := getattr(item, column)) not in (None, "")}
    return {path: plain(getattr(item, column)) for path, column in COPY.items()} | {"removed": removed or None}


def _now_there(numbers) -> dict[int, Item]:
    """The things with these numbers and all that is in their boxes, as the database has them now. Nobody else can
    change them until the transaction is over."""
    found = {}
    wanted = {*numbers} | _inside(numbers)
    while wanted:
        # Always by number, and from the lowest: two who want the same things would otherwise hold some each, and wait
        # for each other. MariaDB does that to itself when it finds rows in two ways in one question.
        for some in batched(sorted(wanted), AT_A_TIME, strict=False):
            found |= {row.pk: row for row in together.held(Item.everything.filter(pk__in=some).order_by("pk"))}
        wanted = _inside(numbers) - found.keys()  # what was put in a box just before that was held
    return found


def _inside(numbers) -> set[int]:
    """What is in the boxes among the things with these numbers."""
    found = set()
    for some in batched(numbers, AT_A_TIME, strict=False):
        found.update(Item.everything.filter(box__in=some).order_by().values_list("pk", flat=True))
    return found


SAME = ("collection_id", "owner_id", "binned_at", "gone")  # what says who may do what with a thing


def _bring_up_to_date(item: Item, now: Item | None) -> None:
    """Someone may have changed a thing after it was opened and before it was ours. What they did stays. But when it
    went elsewhere, whoever opened it may have no say in it any more."""
    if now is None or any(getattr(now, name) != getattr(item, name) for name in SAME if name not in item.altered):
        raise together.Clash
    if not item.withheld:
        together.take_over(item, now)
        for known in ("look", "_prefetched_objects_cache"):
            item.__dict__.pop(known, None)
        if Item.box.is_cached(item):
            Item.box.field.delete_cached_value(item)


class Beside:
    """What changed that isn't about the things themselves: what is in lists and on wish lists, places, and what this
    person noted for themselves. Only they are told of it."""

    NOTED = ("status", "rating", "review", "reads", "times", "pages_read", "seconds_heard")

    def __init__(self, person):
        self.person, self._lists, self._yours, self._wishes = person, {}, {}, {}
        self._places, self._moved, self._again = {}, {}, set()

    def _entries(self, found, items) -> dict[int, list]:
        rows = {}
        for some in batched(items, AT_A_TIME, strict=False):
            entries = found.entries.filter(item__in=some).order_by().values_list("item_id", "added_by_id", "added_at")
            rows |= {item: [by, plain(at)] for item, by, at in entries}
        return rows

    def watch_list(self, found, items) -> None:
        """Before things are put in a list or taken out."""
        items = [getattr(item, "pk", item) for item in items]
        self._lists[found.pk] = (found, items, self._entries(found, items))

    def _noted(self, items) -> dict[int, dict]:
        from hoardstuff.tracking.models import Personal

        rows = {}
        for some in batched(items, AT_A_TIME, strict=False):
            for row in Personal.objects.filter(user=self.person, item__in=some).values("item_id", *self.NOTED):
                rows[row["item_id"]] = {name: plain(row[name]) for name in self.NOTED if row[name]}
        return rows

    def watch_yours(self, items) -> None:
        """Before this person notes something for themselves about these. Until it is over they can't do so from
        another device, so read what they noted after this."""
        list(together.held(get_user_model().objects.filter(pk=self.person.pk)))
        items = [item.pk for item in items]
        self._yours |= {pk: {} for pk in items} | self._noted(items)

    def watch_wishes(self, *wishes) -> None:
        """Before things on this person's own wish lists are changed or removed."""
        from hoardstuff.wishes import undoing

        self._wishes |= undoing.states(wish.pk for wish in wishes)

    def made_wish(self, wish) -> None:
        self._wishes[wish.pk] = None

    def _wished(self) -> dict:
        from hoardstuff.wishes import undoing

        return undoing.changes(self._wishes, undoing.states(self._wishes)) if self._wishes else {}

    def watch_places(self, *places) -> None:
        """Before places are changed or deleted, which the caller holds: see places.hold."""
        from . import place_undoing

        new = {place.pk for place in places} - set(self._places)
        self._places |= place_undoing.states(new) if new else {}

    def made_place(self, place, *, again: bool = False) -> None:
        """*again* is for one that came back with what was in it, and would go with that too."""
        self._places[place.pk] = None
        if again:
            self._again.add(place.pk)

    def took_away(self, number: int, moved: dict) -> None:
        """A place was deleted, which moved these."""
        self._moved[number] = moved

    def _placed(self) -> dict:
        from . import place_undoing

        if not self._places:
            return {}
        now = place_undoing.states(self._places)
        return place_undoing.changes(self._places, now, self._moved, self._again)

    def changed(self) -> dict | None:
        """{"lists": {number: {item: [old, new]}}, "yours": {item: [old, new]}, "wishes": {wish: {path: [old, new]}},
        "places": the same as wishes}, without what is as it was. In JSON every number is a text."""
        lists = {}
        for found, items, before in self._lists.values():
            after = self._entries(found, items)
            if rows := {str(pk): [before.get(pk), after.get(pk)] for pk in items if (pk in before) != (pk in after)}:
                lists[str(found.pk)] = rows
        after = self._noted(self._yours) if self._yours else {}
        yours = {str(pk): [old, after.get(pk, {})] for pk, old in self._yours.items() if old != after.get(pk, {})}
        found = (("lists", lists), ("yours", yours), ("wishes", self._wished()), ("places", self._placed()))
        return {name: rows for name, rows in found if rows} or None


def names(pictures: str | list | None) -> list[str]:
    """The pictures on one side of a change."""
    return [pictures] if isinstance(pictures, str) else pictures or []


def _packed(pictures: list[str]) -> str | list | None:
    return pictures if len(pictures) > 1 else pictures[0] if pictures else None


class Doing:
    """What is being done just now."""

    def __init__(self, person, kind: str):
        self.person, self.kind = person, kind
        self.action: Action | None = None  # once it is over, if it changed anything
        self.beside = Beside(person)
        self._before: dict[int, dict] = {}
        self._made: dict[int, dict] = {}
        self._told: dict[int, dict] = {}  # by thing, {path: [old, new]}
        self._sources: dict[int, str] = {}
        self._rows: dict[str, dict[int, dict]] = {}  # by what they are and by thing: see belongings.py

    def watch(self, items) -> None:
        """Before these things, or the ones with these numbers, are changed. A thing that was read earlier now says
        what others did to it since."""
        new = {
            pk: item for item in items if (pk := getattr(item, "pk", item)) not in self._before and pk not in self._made
        }
        if not new:
            return
        there = _now_there(new)
        for pk, item in new.items():
            if isinstance(item, Item):
                _bring_up_to_date(item, there.get(pk))
        self._before = {pk: state_of(now) for pk, now in there.items()} | self._before

    def watch_rows(self, path: str, items) -> None:
        """Before the files, codes or loans of these things are changed."""
        self.watch(items)
        known = self._rows.setdefault(path, {})
        new = [item.pk for item in items if item.pk not in known]
        known |= {pk: {} for pk in new} | _rows_of(path, new)

    def made(self, item: Item, **more) -> None:
        self._made[item.pk] = self._made.get(item.pk, {}) | more

    def note(self, item: Item, values: dict, source: str = "") -> None:
        known = self._told.setdefault(item.pk, {})
        for path, (old, new) in values.items():
            if path == "picture":  # each is a change of its own, not the next value of the last one
                went, came = known.get(path, (None, None))
                known[path] = [_packed([*names(went), *names(old)]), _packed([*names(came), *names(new)])]
                continue
            known[path] = [known[path][0] if path in known else old, new]
        if source:
            self._sources[item.pk] = source

    def finish(self) -> None:
        there = _now_there({*self._before, *self._made, *self._told})
        after = {pk: state_of(now) for pk, now in there.items()}
        moves = {
            pk: {path: [old[path], now[path]] for path in old if old[path] != now[path]}
            for pk, old in self._before.items()
            if (now := after.get(pk))
        }
        belong: dict[int, dict] = {}
        for path, before in self._rows.items():
            now = _rows_of(path, before)
            for pk, old in before.items():
                if pair := belongings.differ(old, now.get(pk, {})):
                    belong.setdefault(pk, {})[path] = pair
        rows = []
        for pk in dict.fromkeys(chain(self._before, self._made, self._told)):
            if (now := after.get(pk)) is None:
                continue  # deleted
            if pk in self._made:
                more = self._made[pk]
                values = {"made": [None, more | {"place": now["place"]} if more else {}]}
                values |= {"removed": [None, now["removed"]]} if now["removed"] else {}
            else:
                values = moves.get(pk, {})
                around = moves.get(now["box"], {})
                for path in FOLLOWS:
                    if path in values and path in around and around[path][1] == values[path][1]:
                        del values[path]
                told = self._told.get(pk, {})
                values |= {path: pair for path, pair in told.items() if pair[0] != pair[1]}
            values |= belong.get(pk, {})
            if values:
                rows.append((pk, values))
        also = self.beside.changed()
        if not rows and not also:
            return
        self.action = Action.objects.create(by=self.person, kind=self.kind, also=also)
        ItemChange.objects.bulk_create(
            [
                ItemChange(item_id=pk, by=self.person, action=self.action, values=values)
                if not (source := self._sources.get(pk))
                else ItemChange(item_id=pk, source=source, action=self.action, values=values)
                for pk, values in rows
            ],
            batch_size=AT_A_TIME,
        )


def _rows_of(path: str, numbers) -> dict[int, dict]:
    found = {}
    for some in batched(numbers, AT_A_TIME, strict=False):
        found |= belongings.KINDS[path].read(some)
    return found


@contextmanager
def doing(person, kind: str, *items):
    """Everything that is changed in the block is one action. *items* are the things that may change. For one that is
    only known later there is watch(). In one transaction, so ask other services before it."""
    if outer := _now.get():
        outer.watch(items)
        yield outer
        return
    with transaction.atomic():
        done = Doing(person, kind)
        done.watch(items)
        token = _now.set(done)
        try:
            yield done
        finally:
            _now.reset(token)
        done.finish()


def hold(item: Item) -> None:
    """The same for one thing whose changes nobody keeps, such as when it is deleted. In a transaction."""
    _bring_up_to_date(item, _now_there([item.pk]).get(item.pk))


# ---- for what changes things, whether anyone keeps it or not


def watch(*items) -> None:
    if done := _now.get():
        done.watch(items)


def watch_rows(path: str, *items) -> None:
    if done := _now.get():
        done.watch_rows(path, items)


def watch_places(*places) -> None:
    if done := _now.get():
        done.beside.watch_places(*places)


def is_kept() -> bool:
    """Whether what changes now is part of something that can be undone."""
    return _now.get() is not None


def made(item: Item, **more) -> None:
    """Says that a thing is new."""
    if done := _now.get():
        done.made(item, **more)


def note(item: Item, path: str, old, new) -> None:
    if done := _now.get():
        done.note(item, {path: [old, new]})


def described(item: Item, values: dict, *, by, source: str) -> None:
    """What changed in what a thing is, which is kept also when it isn't part of anything that someone did."""
    if done := _now.get():
        done.note(item, values, "" if by else source)
    else:
        item.changes.create(by=by, source=source, values=values)


def adopt(person, item: Item) -> Action | None:
    """Makes an action of a thing's last change, which someone asked its source for."""
    change = item.changes.filter(action=None).exclude(source="").first()
    if change:
        change.action = Action.objects.create(by=person, kind=Action.Kind.SOURCE)
        change.save(update_fields=["action"])
    return change and change.action


# ---- telling


@register.filter
def undo_of(message) -> SimpleNamespace | None:
    """What the button of a message undoes, if it has one."""
    found = re.search(r"\b(un|re)do-(\d+)", message.extra_tags or "")
    return found and SimpleNamespace(pk=int(found[2]), redo=found[1] == "re")


def button(done: Doing | Action | None) -> SimpleNamespace | None:
    """The same for what doesn't come as a message."""
    action = done.action if isinstance(done, Doing) else done
    if action is None or not action.can_undo:
        return None
    return SimpleNamespace(pk=action.pk, redo=action.kind == Action.Kind.UNDO)


def tell(request, text: str, done: Doing | Action | None, *, level=messages.SUCCESS) -> None:
    """The message after a change, with a button that undoes it."""
    undo = button(done)
    messages.add_message(request, level, text, extra_tags=f"{'re' if undo.redo else 'un'}do-{undo.pk}" if undo else "")


# ---- how long


def kept_for():
    """How long all of this is kept. None is for ever."""
    return siteconfig.days("history_days", USUAL_DAYS)


@jobs.every(minutes=60)
def forget() -> None:
    """Deletes what is too old, and what was taken away long enough ago."""
    from hoardstuff.files.models import Attachment
    from hoardstuff.wishes.models import Wish

    now = timezone.now()
    for rows in (Picture.everything, OldPicture.objects, Attachment.everything, Wish.everything):
        with transaction.atomic():
            for one in together.held(rows.filter(dropped_at__lt=now - DROPPED_FOR))[:AT_A_TIME]:
                one.delete()  # held, so that none comes back while it goes
    if (age := kept_for()) is None:
        return
    for model in (ItemChange, Action):
        while old := list(model.objects.filter(at__lt=now - age).order_by().values_list("pk", flat=True)[:AT_A_TIME]):
            model.objects.filter(pk__in=old).delete()


def forget_all(*, kinds=(), beside=(), paths=()) -> None:
    """Takes a feature out of all that was ever done, when its own rows are deleted for good: whole actions of these
    *kinds*, what others did *beside* in it, and its *paths* in what changed about things. So nothing brings it back."""
    Action.objects.filter(kind__in=kinds).delete()
    gone = []
    for change in ItemChange.objects.filter(reduce(or_, (Q(values__has_key=path) for path in paths), Q(pk=None))):
        values = {path: pair for path, pair in change.values.items() if path not in paths}
        if values:
            ItemChange.objects.filter(pk=change.pk).update(values=values)
        else:
            gone.append(change.pk)
    for some in batched(gone, AT_A_TIME, strict=False):
        ItemChange.objects.filter(pk__in=some).delete()
    for action in Action.objects.exclude(also__isnull=True) if beside else ():
        if not action.also.keys() & {*beside}:
            continue
        also = {name: rows for name, rows in action.also.items() if name not in beside} or None
        if also or action.changes.exists():
            Action.objects.filter(pk=action.pk).update(also=also)
        else:
            action.delete()
