"""Which things of a list someone gets to see, and how much of each.

A list is no way around a collection's sharing. Someone sees a thing in it when they can see its collection
anyway, and then as they always do. Otherwise they only see it when whoever added it could have shown it without
a list too, and then only what a collection's public link shows. That goes for the list's owner as well, about what
others added. This is asked each time, so a thing that moves away, or that whoever added it can't see any more, is
gone from the list at once. So is what someone added to a list that they can't open any more."""

import copy
from functools import cached_property, reduce
from operator import or_

from django.contrib.auth import get_user_model
from django.db.models import Q, QuerySet

from hoardstuff.groups.looking_after import kept_by
from hoardstuff.inventory.access import shelves_of
from hoardstuff.inventory.models import ADDS, CHANGES_ALL, HERE, Collection, Item

from .models import ListEntry, ThingList


class Shelves(dict):
    """What shelves_of() gives for each person, asked once."""

    def __missing__(self, person):
        self[person] = found = shelves_of(person)
        return found


def adders_of(*lists: ThingList) -> dict[int, list]:
    """Who added things to these lists besides their owners, by the list's number. Lists without any aren't in it."""
    entries = ListEntry.objects.filter(list__in=lists).exclude(added_by=None).standing().order_by()
    pairs = sorted(entries.values_list("list_id", "added_by_id").distinct())
    people = get_user_model().objects.in_bulk({person for _list, person in pairs}) if pairs else {}
    found = {}
    for number, person in pairs:
        found.setdefault(number, []).append(people[person])
    return found


def may_open(user, shelves) -> Q:
    """The things in these collections that this person could show anyone already, by sharing the collection or by
    moving the thing to one of their own. The same as owning the collection or Item.can_move()."""
    own = [shelf.pk for shelf in shelves if shelf.owner_id == user.pk]
    managed = [shelf.pk for shelf in shelves if shelf.joint and shelf.role_of(user) in CHANGES_ALL]
    joint = [shelf.pk for shelf in shelves if shelf.joint and shelf.role_of(user) in ADDS]
    return (
        Q(collection__in=own)
        | Q(collection__in=[shelf.pk for shelf in shelves], owner__in=[user.pk, *kept_by(user.pk)])
        | Q(collection__in=managed, owner=None)
        | Q(collection__in=joint, owner=None, added_by=user)
    )


def _shut(shelf) -> Collection:
    """The collection as someone sees it who can't open it: like its public page, for everything about a thing."""
    shut = copy.copy(shelf)
    shut.__dict__.pop("fields", None)
    shut.public, shut.role = True, None
    return shut


class Showing:
    """A list as one person sees it. *viewer* is None for whoever has its public link.

    *shelves* and *adders* are for a page with several lists, which has them already."""

    def __init__(self, found: ThingList, viewer=None, *, shelves: Shelves | None = None, adders: list | None = None):
        self.list, self.viewer = found, viewer
        self.mine = viewer is not None and found.owner_id == viewer.pk
        self.shelves = Shelves() if shelves is None else shelves
        self.theirs = {} if viewer is None else self.shelves[viewer]
        self.adders = adders_of(found).get(found.pk, []) if adders is None else adders
        self._shut = {}

    def _by(self, person) -> Q:
        """The entries that this person added, to go with list_entries__list in one filter()."""
        return Q(list_entries__added_by=None if person == self.list.owner else person)

    def _open_by(self, person) -> Q:
        return self._by(person) & may_open(person, self.shelves[person].values())

    def _seen_by(self, person) -> Q:
        """What of theirs shows to the viewer."""
        shelves = self.shelves[person]
        if person == self.viewer:
            return self._by(person) & Q(collection__in=list(shelves))
        both = [pk for pk in shelves if pk in self.theirs]
        return self._by(person) & Q(collection__in=both) | self._open_by(person)

    def _of(self, rule) -> QuerySet:
        """The things in the list that this rule lets through, for the owner or for anyone else who added some."""
        rules = [rule(person) for person in (self.list.owner, *self.adders)]
        return Item.objects.filter(reduce(or_, rules), list_entries__list=self.list)

    @property
    def items(self) -> QuerySet:
        return self._of(self._seen_by)

    @property
    def open_to_all(self) -> QuerySet:
        """What everyone who opens the list gets to see."""
        return self._of(self._open_by)

    @cached_property
    def _known(self) -> dict:
        """The collections that the things of the list can be in, by number."""
        return {pk: shelf for person in (self.list.owner, *self.adders) for pk, shelf in self.shelves[person].items()}

    def ready(self, *items) -> None:
        """Gives each thing the collection that this person may know of. One that they can only see here leads to
        its page in the list."""
        for item in items:
            if item.collection_id in self.theirs:
                item.collection = self.theirs[item.collection_id]
                continue
            if item.collection_id not in self._shut:
                self._shut[item.collection_id] = _shut(self._known[item.collection_id])
            item.collection, item.door = self._shut[item.collection_id], self.list

    def tell_adders(self, *items) -> None:
        """Gives each thing `listed_by`, who added it, and `can_take_out`. Not for a public page."""
        added = dict(self.list.entries.filter(item__in=items).values_list("item_id", "added_by_id"))
        people = {person.pk: person for person in self.adders}
        for item in items:
            item.listed_by = people.get(added.get(item.pk), self.list.owner)
            item.can_take_out = self.mine or item.listed_by == self.viewer

    def get(self, pk: int) -> Item | None:
        item = self.items.filter(pk=pk).first()
        if item:
            self.ready(item)
        return item

    @property
    def kept_back(self) -> int:
        """How many things its owner added that others only see if they could already."""
        owner = self.list.owner
        shelves = self.shelves[owner]
        added = Item.objects.filter(self._by(owner), list_entries__list=self.list, collection__in=list(shelves))
        return added.exclude(may_open(owner, shelves.values())).count()


def all_of(user, lists: list[ThingList]) -> tuple[dict[int, Showing], dict[int, list[int]]]:
    """Each of these lists as this person sees it, and the numbers of the things they see in it, by title."""
    shelves, adders = Shelves(), adders_of(*lists)
    showing = {found.pk: Showing(found, user, shelves=shelves, adders=adders.get(found.pk, [])) for found in lists}
    rows: dict[int, list[int]] = {found.pk: [] for found in lists}
    # In one go for the lists that only this person adds to, which can be many.
    alone = [found.pk for found in lists if found.owner_id == user.pk and found.pk not in adders]
    own = Q(
        list__in=alone, added_by=None, item__collection__in=list(shelves[user]),
        **{f"item__{name}": value for name, value in HERE.items()},
    )  # fmt: skip
    for one, item in ListEntry.objects.filter(own).order_by("item__sort_title", "item_id").values_list("list", "item"):
        rows[one].append(item)
    for found in lists:
        if found.pk not in alone:
            rows[found.pk] = list(showing[found.pk].items.order_by("sort_title", "pk").values_list("pk", flat=True))
    return showing, rows
