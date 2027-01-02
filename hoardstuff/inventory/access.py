"""Who may open what. Every page gets its collections and things from here, and what someone can't see doesn't exist
as far as they are told. The rules are in docs/architecture.md, "Who can do what"."""

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from hoardstuff import public_links

from . import history
from .models import ADDS, CHANGES_ALL, Collection, Item


def collections_of(user):
    """The collections this person sees, with their people."""
    return Collection.objects.visible_to(user).with_people()


def shelves_of(user, **only) -> dict[int, Collection]:
    """The same by number, each with the `role` this person has in it. *only* narrows them, such as to a type."""
    found = {shelf.pk: shelf for shelf in collections_of(user).filter(**only)}
    for shelf in found.values():
        shelf.role = shelf.role_of(user)
    return found


def shelve(items, shelves: dict[int, Collection]) -> list:
    """Gives each thing its collection, from those that shelves_of() fetched with all that a page asks about them.
    Left to itself, every thing asks the database for its own."""
    items = list(items)
    for item in items:
        item.collection = shelves[item.collection_id]
    return items


def for_a_job(items) -> list[Item]:
    """The same for a job that runs on its own, and so works for nobody in particular."""
    items = list(items)
    numbers = {item.collection_id for item in items}
    return shelve(items, Collection.objects.select_related("type", "owner").in_bulk(numbers))


def open_collection(user, pk: int, *roles: str) -> Collection:
    """The collection, if *user* may use it this way. Who can't see it is told it doesn't exist."""
    found = get_object_or_404(collections_of(user), pk=pk)
    found.role = found.role_of(user)
    if roles and found.role not in roles:
        raise PermissionDenied
    return found


def open_item(user, pk: int, *roles: str) -> Item:
    item = get_object_or_404(Item, pk=pk)
    item.collection = open_collection(user, item.collection_id, *roles)
    return item


def open_to_change(user, pk: int) -> Item:
    item = open_item(user, pk)
    if not item.can_change(user):
        raise PermissionDenied
    return item


def open_public(token: str) -> Collection:
    """The collection with this public link, for anyone at all."""
    shelf = public_links.opened(Collection.objects.select_related("type"), token)
    shelf.role = None
    return shelf


def open_public_item(token: str, pk: int) -> Item:
    shelf = open_public(token)
    thing = get_object_or_404(shelf.items, pk=pk)
    thing.collection = shelf
    return thing


# ---- what someone may do with a thing in a collection


def owners_for(shelf, user) -> list:
    """Who this person may say a thing belongs to. None is everyone."""
    people = shelf.people if shelf.role in CHANGES_ALL else [user]
    return [None, *people] if shelf.joint else people


def owners_to_pick(thing, user) -> list:
    """The same for a thing that is there already. Nobody who can't say whose it is now can give it away."""
    owners = owners_for(thing.collection, user)
    return owners if thing.belongs_to in owners else []


def targets_for(user, thing, shelves=None) -> list[Collection]:
    """Where this person may move a thing: collections of the same type that they add to. *shelves* are those of the
    type that they see, when they are fetched already."""
    if thing.box_id or not thing.can_move(user):
        return []
    if shelves is None:
        shelves = collections_of(user).filter(type=thing.collection.type_id)
    return [shelf for shelf in shelves if shelf.pk != thing.collection_id and shelf.role_of(user) in ADDS]


def move_to(thing, target, *, by) -> None:
    """Moves a thing to one of targets_for(). Its owner goes with it. What was everyone's becomes the mover's where
    nothing is everyone's."""
    history.watch(thing)
    thing.owner = thing.belongs_to or (None if target.joint else by)
    thing.collection = target
    thing.save()
