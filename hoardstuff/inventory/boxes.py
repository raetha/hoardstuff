"""Box sets: one thing on the shelf with others in it.

What is in a box is a thing of its own, so each film has its own details, rating and lists. It names its box, and
whose it is, which collection it is in, where it stands and how many copies there are always follow that: see
Item.save(). A shelf shows the box, and searching finds both. A box can't be in another box."""

import re

from django.db import transaction
from django.db.models import Count

from . import copies, details, seasons
from .models import Item

MOST_LINES = 200
LONGEST_LINE = 400
LIKE_THE_BOX = ("format", "platform")  # the fields that a thing in a box starts with


def fill(box: Item, items, *, by) -> int:
    """Puts things that are in the same collection in a box, and says how many went in. Callers check that *by* may
    change the box."""
    with transaction.atomic():
        moved = 0
        for item in items:
            if can_go_in(box, item, by):
                item.box = box
                item.save()
                moved += 1
    return moved


def can_go_in(box: Item, item: Item, user) -> bool:
    """Whether someone may put a thing in a box. It has to be the same person's, since a box can't be shared out."""
    if item.pk == box.pk or box.box_id or item.box_id or item.collection_id != box.collection_id:
        return False
    return item.belongs_to == box.belongs_to and item.can_change(user) and not item.contents.exists()


def empty(box: Item) -> int:
    """Takes everything out. The things stay in the collection."""
    things = list(box.contents.all())
    for item in things:
        take_out(item)
    return len(things)


def take_out(item: Item) -> None:
    item.box = None
    item.save()


def start(box: Item, *, by) -> Item:
    """A new thing in a box, not saved yet."""
    item = Item(collection=box.collection, box=box, added_by=by)
    item.follow(box)
    known = {field["key"] for field in box.collection.type.fields}
    item.data = {key: box.data[key] for key in LIKE_THE_BOX if key in known and box.data.get(key)}
    return item


def add_titles(box: Item, text: str, *, by) -> list[Item]:
    """Adds a thing for each line, such as "Alien (1979)". Ones that are in there already are left out."""
    there = {item.called.casefold() for item in box.contents.all()}
    has, made = box.collection.type.has, []
    for line in text.splitlines()[:MOST_LINES]:
        item, title = start(box, by=by), " ".join(line[:LONGEST_LINE].split())
        if (dated := re.search(r" ?\((\d{4})\)$", title, re.ASCII)) and dated.start():
            title, item.year = title[: dated.start()], int(dated[1])
        if has.seasons:
            title, held, _ = seasons.from_shop(title)
            item.data |= {seasons.FIELD: held} if held else {}
        item.title = title[:300]
        if item.title and item.called.casefold() not in there:
            there.add(item.called.casefold())
            if has.one_maker:  # the films in a box are often by several people
                item.maker = box.maker
            details.save(item, before={}, by=by)
            made.append(item)
    return made


def copy_contents(box: Item, other: Item, *, by) -> None:
    """Gives a new copy of a box what is in the other one, without what is noted about those copies."""
    for thing in other.contents.all():
        thing.collection = other.collection
        item = Item(collection=box.collection, box=box, added_by=by)
        copies.start_like(item, thing, by=by)
        item.save()
        copies.copy_cover(item, thing)


def tell(*items) -> None:
    """Notes on each thing how many are in it."""
    wholes = [item.pk for item in items if not item.box_id]
    held = Item.objects.filter(box__in=wholes).order_by().values_list("box").annotate(Count("pk"))
    counts = dict(held) if wholes else {}
    for item in items:
        item.inside = counts.get(item.pk, 0)
