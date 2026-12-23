"""Which things of a list someone gets to see, and how much of each.

A list is no way around a collection's sharing. Someone sees a thing in it when they can see its collection
anyway, and then as they always do. Otherwise they only see it when the list's owner could have shown it without
a list too, and then only what a collection's public link shows. This is asked each time, so a thing that moves
away or that the list's owner can't see any more is gone from the list at once."""

import copy

from django.db.models import Q

from hoardstuff.inventory.models import ADDS, CHANGES_ALL, Collection, Item

from .models import ThingList


def shelves_of(user) -> dict:
    """The collections someone can see, by number."""
    found = {shelf.pk: shelf for shelf in Collection.objects.visible_to(user).with_people()}
    for shelf in found.values():
        shelf.role = shelf.role_of(user)
    return found


def may_open(user, shelves) -> Q:
    """The things in these collections that this person could show anyone already, by sharing the collection or by
    moving the thing to one of their own. The same as owning the collection or Item.can_move()."""
    own = [shelf.pk for shelf in shelves if shelf.owner_id == user.pk]
    managed = [shelf.pk for shelf in shelves if shelf.joint and shelf.role_of(user) in CHANGES_ALL]
    joint = [shelf.pk for shelf in shelves if shelf.joint and shelf.role_of(user) in ADDS]
    return (
        Q(collection__in=own)
        | Q(collection__in=[shelf.pk for shelf in shelves], owner=user)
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

    *theirs* and *owners* are what shelves_of() gives for the two, for a page that has them already."""

    def __init__(self, found: ThingList, viewer=None, *, theirs: dict | None = None, owners: dict | None = None):
        self.list, self.viewer = found, viewer
        self.mine = viewer is not None and found.owner_id == viewer.pk
        if viewer is None:
            theirs = {}
        elif theirs is None:
            theirs = shelves_of(viewer)
        self.theirs = theirs
        self.owners = theirs if self.mine else shelves_of(found.owner) if owners is None else owners
        self._shut = {}

    @property
    def rule(self) -> Q:
        """What a thing has to be to show, besides being in the list."""
        seen = Q(collection__in=list(self.owners))
        if self.mine:
            return seen
        both = [pk for pk in self.owners if pk in self.theirs]
        return seen & (Q(collection__in=both) | may_open(self.list.owner, self.owners.values()))

    @property
    def items(self):
        return Item.objects.filter(self.rule, list_entries__list=self.list)

    def ready(self, *items) -> None:
        """Gives each thing the collection that this person may know of. One that they can only see here leads to
        its page in the list."""
        for item in items:
            if item.collection_id in self.theirs:
                item.collection = self.theirs[item.collection_id]
                continue
            if item.collection_id not in self._shut:
                self._shut[item.collection_id] = _shut(self.owners[item.collection_id])
            item.collection, item.door = self._shut[item.collection_id], self.list

    def get(self, pk: int) -> Item | None:
        item = self.items.filter(pk=pk).first()
        if item:
            self.ready(item)
        return item

    @property
    def kept_back(self) -> int:
        """How many things its owner sees in it that others only see if they could already."""
        return self.items.exclude(may_open(self.list.owner, self.owners.values())).count()
