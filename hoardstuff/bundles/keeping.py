"""Which bundles a thing is in, and putting things in and out. Everything about that is here, for pages, plugins and
exports alike.

A row says how many copies of a thing are in a bundle. Someone can sell some of them or lower the count anywhere, so
what a row says is only taken for as many as there are, the oldest rows first. That way nothing has to be put right
when that happens, and undoing it brings the bundle back too."""

from django.db import transaction

from hoardstuff.inventory.models import ADDS, CHANGES_ALL, Collection, Item, Place

from . import kinds
from .kinds import Kind
from .models import Bundle, Inside

# ---- the bundles of a collection


def of_kind(kind: Kind, shelf=None):
    """All bundles of a kind, or those of one collection. Whether that can have any is for Kind.fits."""
    found = Bundle.objects.filter(plugin=kind.plugin, kind=kind.key)
    return found.filter(collection=shelf) if shelf else found


def start(kind: Kind, shelf, name: str, data: dict, *, owner=None, place=None) -> Bundle:
    """The caller has asked whether the person may."""
    bundle = Bundle(collection=shelf, plugin=kind.plugin, kind=kind.key, owner=owner if kind.owned else None)
    return change(bundle, name=name, data=data, place=place)


def change(bundle: Bundle, **values) -> Bundle:
    """Writes the name, the place or the data of a bundle."""
    for name, value in values.items():
        setattr(bundle, name, value)
    if "data" in values:
        bundle.data = kinds.of(bundle).clean(bundle.data)
        if bundle.data is None:
            raise ValueError("this says nothing that a bundle of this kind can be")
    bundle.name = bundle.name[: Bundle.LONGEST]
    bundle.save()
    return bundle


def can_change(bundle: Bundle, user) -> bool:
    role = bundle.collection.role_of(user)
    return role in CHANGES_ALL or role in ADDS and bundle.owner_id == user.pk


def open_to(kind: Kind, shelf, user) -> list[Bundle]:
    """The bundles of a collection that this person can put things in."""
    if not kind.fits(shelf) or shelf.role_of(user) not in ADDS:
        return []
    found = list(of_kind(kind, shelf).select_related("owner", "place"))
    for bundle in found:
        bundle.collection = shelf
    return [bundle for bundle in found if can_change(bundle, user)]


def called(shelves, words: str) -> list[Bundle]:
    """What people play with or fill themselves, with all of these words in its name."""
    words = words.casefold().split()
    known = {kind: [pk for pk, shelf in shelves.items() if kind.fits(shelf)] for kind in kinds.holding()}
    if not words:
        return []
    return [
        bundle
        for kind, some in known.items()
        if some
        for bundle in of_kind(kind).filter(collection__in=some)
        if all(word in bundle.name.casefold() for word in words)
    ]


# ---- what is where


def rows_of(items) -> dict[int, list[Inside]]:
    """Where the copies of these things are, by the number of each. A row's `count` is how many are really in there,
    and one that has none isn't given."""
    items = {item.pk: item for item in items}
    rows = Inside.objects.here().select_related("bundle")
    # A whole collection is more than a database takes as a list.
    if len(items) > 500:
        rows = rows.filter(bundle__collection__in={item.collection_id for item in items.values()})
    else:
        rows = rows.filter(item__in=items)
    found: dict[int, list[Inside]] = {}
    left = {pk: item.copies for pk, item in items.items()}
    for row in rows.order_by("added_at", "pk"):
        if row.item_id not in left:
            continue
        row.count = min(row.count, left[row.item_id])
        left[row.item_id] -= row.count
        if row.count:
            found.setdefault(row.item_id, []).append(row)
    return found


def tell(*items) -> dict[int, list[Inside]]:
    """Gives each thing `bundled`, its rows, and `free`, how many copies are in no bundle."""
    rows = rows_of(items)
    for item in items:
        item.bundled = rows.get(item.pk, [])
        item.free = item.copies - sum(row.count for row in item.bundled)
    return rows


def holding(user, items) -> dict[int, list[tuple[Inside | None, int]]]:
    """How many copies of each of these are in which bundle, as its row. One in a bundle that this person can't see is
    None, so that the numbers still add up."""
    known = {item.collection_id for item in items}
    seen = set(Collection.objects.visible_to(user).filter(pk__in=known).values_list("pk", flat=True))
    return {
        pk: [(row if row.bundle.collection_id in seen else None, row.count) for row in rows]
        for pk, rows in rows_of(items).items()
    }


def at(places, shelves) -> list[Bundle]:
    """The bundles that hold things and are kept in one of these places themselves."""
    found = Bundle.objects.filter(place__in=places, collection__in=shelves)
    return [
        bundle for bundle in found if kinds.of(bundle).holds and kinds.of(bundle).fits(shelves[bundle.collection_id])
    ]


def by_kind(shelves) -> dict[Kind, dict[int, tuple[Bundle, ...]]]:
    """For a search: which bundles each thing is in, for every kind that holds things."""
    return {kind: by_item(kind, shelves) for kind in kinds.holding()}


def by_item(kind: Kind, shelves) -> dict[int, tuple[Bundle, ...]]:
    """The bundles of a kind that each thing is in. A thing in none isn't there."""
    known = [pk for pk, shelf in shelves.items() if kind.fits(shelf)]
    bundles = {one.pk: one for one in of_kind(kind).filter(collection__in=known)} if known else {}
    if not bundles:
        return {}
    found: dict[int, dict] = {}
    rows = Inside.objects.here().filter(bundle__in=bundles, count__gt=0).order_by()
    for item, bundle in rows.values_list("item_id", "bundle_id"):
        found.setdefault(item, {})[bundle] = bundles[bundle]
    return {item: tuple(some.values()) for item, some in found.items()}


def inside_of(bundle: Bundle) -> list[Inside]:
    """What is in a bundle, each with its thing and how many are really there."""
    rows = list(bundle.inside.here().select_related("item__owner").order_by("item__sort_title", "item_id", "part"))
    return _as_they_are(rows, {bundle.pk: bundle})


def inside_all(bundles) -> dict[int, list[Inside]]:
    """The same for several bundles, by the number of each, with what was put in first first."""
    bundles = {bundle.pk: bundle for bundle in bundles}
    rows = Inside.objects.here().filter(bundle__in=bundles).select_related("item").order_by("added_at", "pk")
    found: dict[int, list[Inside]] = {pk: [] for pk in bundles}
    for row in _as_they_are(list(rows), bundles):
        found[row.bundle_id].append(row)
    return found


def _as_they_are(rows: list[Inside], bundles: dict[int, Bundle]) -> list[Inside]:
    items = {row.item_id: row.item for row in rows}
    there = {row.pk: row.count for some in rows_of(items.values()).values() for row in some}
    found = []
    for row in rows:
        if row.pk in there:
            row.count, row.item, row.bundle = there[row.pk], items[row.item_id], bundles[row.bundle_id]
            row.item.collection = row.bundle.collection
            found.append(row)
    return found


# ---- putting in and taking out


def _hold(item: Item) -> list[Inside]:
    """The rows of a thing, for changing them. Nobody else can until it is done."""
    held = Item.objects.select_for_update().get(pk=item.pk)
    item.copies = held.copies
    return settle(held)


def settle(item: Item) -> list[Inside]:
    """Brings the rows of a thing down to what is really there, and gives them. Before there come to be more copies of
    it, or before some are put in another bundle: an older row that says more would take those."""
    rows = rows_of([item]).get(item.pk, [])
    there = {row.pk: row.count for row in rows}
    for row in Inside.objects.here().filter(item=item):
        if row.count != there.get(row.pk, 0):
            _write(row, there.get(row.pk, 0))
    return rows


def _write(row: Inside, count: int) -> None:
    if count > 0:
        Inside.objects.filter(pk=row.pk).update(count=count)
    else:
        Inside.objects.filter(pk=row.pk).delete()


@transaction.atomic
def put(bundle: Bundle, item: Item, count: int = 1, part: str = "", *, from_others: bool = False) -> int:
    """Puts copies of a thing in a bundle, and says how many. Those that are in none go first. *from_others* also takes
    them out of the others. The caller has asked whether the person may."""
    known = kinds.of(bundle).parts
    part = part or known[0]
    if item.collection_id != bundle.collection_id or part not in known:
        return 0
    rows = _hold(item)
    free = item.copies - sum(row.count for row in rows)
    many = min(count, free)
    if from_others:
        for row in reversed(rows):
            if many == count:
                break
            if row.bundle_id != bundle.pk:
                taken = min(row.count, count - many)
                _write(row, row.count - taken)
                many += taken
    if many <= 0:
        return 0
    there = next((row for row in rows if row.bundle_id == bundle.pk and row.part == part), None)
    Inside.objects.update_or_create(
        bundle=bundle, item=item, part=part, defaults={"count": many + (there.count if there else 0)}
    )
    return many


@transaction.atomic
def put_any(bundle: Bundle, item: Item, count: int = 1, part: str = "", *, from_others: bool = False) -> int:
    """Like put(), but when copies of this thing that are just the same are kept in several places, any of them will do.
    Those without a place go first."""
    from hoardstuff.inventory import copies

    piles, many = copies.any_of(item), 0
    for others in (False, True) if from_others else (False,):
        for pile in piles:
            if many < count:
                many += put(bundle, pile, count - many, part, from_others=others)
    return many


@transaction.atomic
def take_out(row: Inside, count: int | None = None) -> int:
    """Takes copies out of a bundle, or all that this row has."""
    now = next((one for one in _hold(row.item) if one.pk == row.pk), None)
    if now is None:
        return 0
    count = now.count if count is None else min(count, now.count)
    _write(now, now.count - count)
    return count


@transaction.atomic
def shift(row: Inside, part: str, count: int | None = None) -> int:
    """Moves copies to another part of the bundle."""
    if part == row.part or part not in kinds.of(row.bundle).parts:
        return 0
    many = take_out(row, count)
    return put(row.bundle, row.item, many, part) if many else 0


# ---- for inventory/copies.py and inventory/parting.py


def split(item: Item, apart: Item) -> None:
    """Some copies became a thing of their own. The bundles keep those that stay, and only what doesn't fit in them any
    more goes with the others."""
    left, room = item.copies, apart.copies
    for row in item.inside_of.order_by("added_at", "pk"):
        stays = min(row.count, left)
        goes = min(row.count - stays, room)
        left, room = left - stays, room - goes
        if stays != row.count:
            _write(row, stays)
        if goes:
            made = Inside.objects.create(bundle_id=row.bundle_id, item=apart, part=row.part, count=goes)
            Inside.objects.filter(pk=made.pk).update(added_at=row.added_at)


def take_over(item: Item, other: Item) -> list[list]:
    """Two things are counted as one now, and so are their copies in each bundle. Gives what the other one was in, for
    give_back()."""
    was = [[row.bundle_id, row.part, row.count] for row in other.inside_of.all()]
    mine = {(row.bundle_id, row.part): row for row in item.inside_of.all()}
    for row in other.inside_of.all():
        if there := mine.get((row.bundle_id, row.part)):
            _write(there, there.count + row.count)
        else:
            Inside.objects.filter(pk=row.pk).update(item=item)
    return was


def give_back(item: Item, other: Item, was: list[list]) -> None:
    """The opposite. What was taken out of a bundle since stays out of it."""
    other.inside_of.all().delete()
    mine = {(row.bundle_id, row.part): row for row in item.inside_of.all()}
    for bundle, part, count in was:
        if there := mine.get((bundle, part)):
            goes = min(count, there.count)
            _write(there, there.count - goes)
            made = Inside.objects.create(bundle_id=bundle, item=other, part=part, count=goes)
            Inside.objects.filter(pk=made.pk).update(added_at=there.added_at)


def move_along(person, shelf, to) -> None:
    """Someone took their things to another collection, and so their bundles."""
    bundles = Bundle.objects.filter(collection=shelf, owner=person)
    seen = list(Place.objects.visible_to(person).values_list("pk", flat=True))
    bundles.filter(place__isnull=False).exclude(place__in=seen).update(place=None)
    bundles.update(collection=to)
