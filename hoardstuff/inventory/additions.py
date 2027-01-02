"""Things that belong with another one: the expansions of a board game, the add-ons of a video game, or whatever goes
with a thing of a type that someone made. CollectionType.additions says what those are called, or that there are none.

Each is a thing of its own, with a place, an owner and a price, since it was bought by itself. An Addition says what
it belongs with. That can be several games, or one that isn't here, which is then found when it comes. A shelf shows
the game, with how many belong with it. One whose game isn't on that shelf stands there by itself."""

import logging
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Exists, F, OuterRef, Q
from django.utils import timezone

from hoardstuff import connections, jobs, lookup
from hoardstuff.lookup.series import plain_title

from . import history
from .models import ADDS, HERE, Addition, AdditionList, Collection, Item, _without_article

log = logging.getLogger(__name__)
KINDS = ("Expansion", "Accessory")  # of a board game, that belong with another one
# Where the name of the game ends in that of its expansion: "Catan: Seafarers", "Root – The Exiles".
ENDS = re.compile(r"[:–—(]|\s-\s")
AT_A_TIME = 10
BASE_HERE = {f"base__{name}": value for name, value in HERE.items()}
ITEM_HERE = {f"item__{name}": value for name, value in HERE.items()}


def is_added(item) -> bool:
    """Whether it says of itself that it belongs with something."""
    return item.data.get("format") in KINDS


def _number(item) -> str:
    """Its number at its source, without the platform."""
    return item.source_id.partition("@")[0]


def _fits(one, other) -> bool:
    """An add-on for one console is of no use on another."""
    mine, theirs = one.data.get("platform"), other.data.get("platform")
    return not mine or not theirs or mine == theirs


# ---- what belongs with what


def settle(item: Item, told=(), *, new: bool = False) -> None:
    """Puts a thing with what it belongs with, and what belongs with it, as far as that is sure. *told* is what its
    source says it is an expansion of. What someone set apart stays apart. A *new* thing can have nothing yet, which
    saves asking for each thing of a long list that someone brings in."""
    if not item.collection.type.additions or item.gone or item.binned_at:
        return
    with transaction.atomic():
        _note(item, told)
        rows = list(item.belongs_with.select_related("base")) if told or not new else []
        for row in rows:
            if not row.apart and not _is_here(row.base) and (base := _best(item, _known_as(row, item))):
                _put(row, base)
        if not rows and is_added(item) and (base := _by_title(item, new=new)):
            if new:
                item.belongs_with.create(base=base, **_named(base))
            else:
                join(item, base)
        _take_in(item)


def _named(base: Item) -> dict:
    """What an Addition says about the thing it is for, to find it again."""
    return {"title": base.title, "source": base.source, "source_id": _number(base)[:80]}


def _is_here(base) -> bool:
    return base is not None and not base.gone and not base.binned_at


def _note(item: Item, told) -> None:
    """Keeps what a source says that a thing belongs with."""
    rows = list(item.belongs_with.all()) if told else []
    for one in told:
        number, title = str(one.get("source_id", ""))[:80], str(one.get("title", ""))
        same = [
            row for row in rows
            if (row.source, row.source_id) == (item.source, number) or row.key == plain_title(title[:300])[:200]
        ]  # fmt: skip
        if not title or same:
            continue
        rows.append(item.belongs_with.create(title=title, source=item.source, source_id=number))


def _around(item: Item):
    """The other things that it could belong with: on the same shelf, or on another one of the same person."""
    shelf = item.collection
    # Asked by itself: with their numbers, a database finds a title on a shelf of thousands by its index.
    shelves = list(Collection.objects.filter(type=shelf.type_id, owner=shelf.owner_id).values_list("pk", flat=True))
    found = Item.objects.filter(collection__in=shelves).exclude(pk=item.pk)
    return found.select_related("owner", "collection__owner")


def _known_as(row: Addition, item: Item) -> list[Item]:
    """The things that are what *row* names."""
    asked = Q(sort_title=_without_article(row.title))
    if row.source_id:
        asked |= Q(source=row.source, source_id=row.source_id)
        asked |= Q(source=row.source, source_id__startswith=f"{row.source_id}@")
    return [one for one in _around(item).filter(asked) if _is_it(one, row)]


def _is_it(item: Item, row: Addition) -> bool:
    if row.source_id and item.source == row.source and item.source_id:
        return _number(item) == row.source_id  # and not something else that is called the same
    return plain_title(item.title)[:200] == row.key and not is_added(item)


def _best(item: Item, found: list[Item], *, new: bool = False) -> Item | None:
    """Which of these it belongs with: on the same shelf rather than another, and of the same person."""

    def far(one) -> tuple:
        return one.collection_id != item.collection_id, one.belongs_to != item.belongs_to, one.pk

    near = [one for one in found if _fits(one, item)]
    near = [one for one in near if one.collection_id == item.collection_id or one.belongs_to == item.belongs_to]
    return next((one for one in sorted(near, key=far) if new or not _loops(item, one)), None)


def _games_in(title: str) -> list[str]:
    """What the game may be called that an expansion of this name is for, as in sort_title, the longest first."""
    names = [title[: end.start()].strip() for end in ENDS.finditer(title)]
    return [_without_article(name)[:300] for name in reversed(names) if name]


def _by_title(item: Item, *, new: bool = False) -> Item | None:
    """The game that an expansion is named after, by the longest name that fits."""
    if not (names := _games_in(item.title)):
        return None
    found = list(_around(item).filter(sort_title__in=set(names)))
    for name in names:
        if base := _best(item, [one for one in found if one.sort_title == name], new=new):
            return base
    return None


def _take_in(item: Item) -> None:
    """Finds what was here before the game it belongs with."""
    shelf = item.collection
    waiting = Addition.objects.filter(
        apart=False, item__collection__type=shelf.type_id, item__collection__owner=shelf.owner_id, **ITEM_HERE
    )
    asked = Q(key=plain_title(item.title)[:200])
    if item.source_id:
        asked |= Q(source=item.source, source_id=_number(item))
    waiting = waiting.exclude(Q(base__isnull=False) & Q(**BASE_HERE)).exclude(item=item).filter(asked)
    for row in waiting.select_related("item__collection__owner", "item__owner"):
        if _is_it(item, row) and _best(row.item, [item]):
            _put(row, item)
    bare = _around(item).filter(~Exists(Addition.objects.filter(item=OuterRef("pk"))))
    named = bare.filter(sort_title__startswith=item.sort_title).values_list("pk", "title", "data")
    likely = [pk for pk, title, data in named if data.get("format") in KINDS and item.sort_title in _games_in(title)]
    for one in _around(item).filter(pk__in=likely) if likely else ():
        if _by_title(one) == item:
            join(one, item)


def _put(row: Addition, base: Item) -> None:
    """Says which thing here a row is about."""
    if row.item.belongs_with.filter(base=base).exclude(pk=row.pk).exists():
        row.delete()  # it was known under another name already
        return
    row.base = base
    row.save()


def _loops(item: Item, base: Item) -> bool:
    """Whether *base* belongs with *item*, itself or through others. Then neither would be on the shelf."""
    seen, asked = set(), {base.pk}
    while asked:
        if item.pk in asked:
            return True
        seen |= asked
        above = Addition.objects.filter(item__in=asked, apart=False, base__isnull=False)
        asked = set(above.values_list("base_id", flat=True)) - seen
    return False


def find_listed(item: Item) -> None:
    """Puts something that was just added with the games that a source lists it for."""
    if not item.collection.type.additions or item.belongs_with.exists():
        return
    lists = AdditionList.objects.filter(item__in=_around(item).filter(collection=item.collection), off=False)
    for row in lists.exclude(members=[]).select_related("item"):
        if _fits(row.item, item) and row.whole().matches([item]):
            join(item, row.item)


def can_join(item: Item, base: Item) -> bool:
    return item.pk != base.pk and item.collection.type_id == base.collection.type_id and not _loops(item, base)


@transaction.atomic
def join(item: Item, base: Item) -> bool:
    """Puts a thing with the one it belongs with, and says whether it could. Callers check that someone may change
    *item*, and sees *base*."""
    # Locked, so that two people can't put each with the other at once.
    list(Item.objects.select_for_update().filter(pk__in=[item.pk, base.pk]).order_by("pk").values_list("pk"))
    if not can_join(item, base):
        return False
    key = plain_title(base.title[:300])[:200]
    row = item.belongs_with.filter(base=base).first() or item.belongs_with.filter(base=None, key=key).first()
    row = row or Addition(item=item)
    row.apart = False
    for name, value in _named(base).items():
        setattr(row, name, value)
    _put(row, base)
    return True


def bases(item: Item) -> list[int]:
    """The numbers of what a thing belongs with, as history.py keeps them."""
    rows = item.belongs_with.filter(apart=False, base__isnull=False)
    return sorted(rows.order_by().values_list("base_id", flat=True))


@contextmanager
def by_hand(item: Item):
    """Around what someone says about what a thing belongs with, so that they can undo it. What is found by itself,
    such as when a game is added, isn't part of what they did."""
    before = bases(item)
    yield
    history.note(item, "goes_with", before, bases(item))


def part(item: Item, base: Item) -> None:
    """Says that a thing doesn't belong there. That is kept, so that a source or its name doesn't put it back."""
    item.belongs_with.filter(base=base).update(apart=True)


def copy(item: Item, other: Item) -> None:
    """Puts a copy that was set apart with what the other one belongs with."""
    have = set(item.belongs_with.values_list("base_id", flat=True))
    for row in other.belongs_with.exclude(base_id__in=have - {None}):
        row.pk, row.item = None, item
        row._state.adding = True
        row.save()


def take_over(item: Item, other: Item) -> list[int]:
    """What belonged with another copy that is about to be counted with this one. Gives the numbers of the rows."""
    here = set(item.additions.values_list("item_id", flat=True)) | {item.pk}
    moved = list(other.additions.exclude(item__in=here).values_list("pk", flat=True))
    other.additions.filter(pk__in=moved).update(base=item)
    return moved


# ---- for a shelf


def standing(items, shelf):
    """The things of a shelf without those that belong with another one among them. That one shows how many."""
    if not shelf.type.additions:
        return items
    # Not with Exists: SQLite would then go through all the games again for each thing.
    among = Addition.objects.filter(apart=False, base__in=items.order_by().values("pk"))
    return items.exclude(pk__in=among.order_by().values("item"))


def pairs(shelf: int) -> dict[int, list[int]]:
    """What each thing on a shelf belongs with there, by number."""
    rows = Addition.objects.filter(apart=False, item__collection=shelf, base__collection=shelf, **BASE_HERE)
    found = {}
    for item, base in rows.values_list("item_id", "base_id"):
        found.setdefault(item, []).append(base)
    return found


def along_with(shelves) -> set[int]:
    """The things that belong with another one, by number."""
    rows = Addition.objects.filter(apart=False, base__isnull=False, item__collection__in=list(shelves), **BASE_HERE)
    return set(rows.values_list("item_id", flat=True))


def tell(*items) -> None:
    """Notes on each thing how many belong with it in its collection."""
    asked = [item.pk for item in items if item.collection.type.additions]
    counts = {}
    if asked:
        rows = Addition.objects.filter(base__in=asked, apart=False, item__collection=F("base__collection"), **ITEM_HERE)
        counts = dict(rows.order_by().values_list("base").annotate(Count("pk")))
    for item in items:
        item.along = counts.get(item.pk, 0)


def with_it(thing: Item, shelves):
    """The things that belong with this one, in these collections."""
    rows = Addition.objects.filter(item=OuterRef("pk"), base=thing, apart=False)
    return Item.objects.filter(Exists(rows), collection__in=list(shelves)).order_by("year", "sort_title", "pk")


def that_go_along(thing: Item, user, *, among=()) -> list[Item]:
    """What this person can move or remove together with it: on the same shelf, and not in a box set. What also goes
    with something that stays there, so is not *among* those that go, stays too."""
    if not thing.collection.type.additions:
        return []
    others = Addition.objects.filter(item=OuterRef("pk"), apart=False, base__collection=thing.collection_id)
    others = others.filter(**BASE_HERE).exclude(base__in=[*among, thing.pk])
    found = with_it(thing, [thing.collection_id]).filter(~Exists(others), box=None).select_related("owner")
    found = list(found)
    for one in found:
        one.collection = thing.collection
    return [one for one in found if one.can_change(user)]


# ---- for the page of a thing


@dataclass
class Shown:
    """What belongs with a thing, as far as one person may know."""

    had: list[Item] = field(default_factory=list)
    row: AdditionList | None = None  # what a source said, if one was asked
    spots: list = field(default_factory=list)  # series.Spot

    def _of(self, state: str) -> list:
        return [spot for spot in self.spots if spot.state == state]

    @property
    def missing(self) -> list:
        return self._of("missing")

    @property
    def coming(self) -> list:
        return self._of("coming")

    @property
    def beside(self) -> list:
        return self._of("beside")

    @property
    def left(self) -> list:
        return self._of("left")


def lay_out(user, thing: Item, shelves: dict) -> Shown:
    """What belongs with a thing, and what a source lists that this person lacks. *shelves* are the collections of
    its type that they see."""
    from .access import shelve
    from .series import spot_of

    linked = shelve(with_it(thing, shelves).select_related("owner"), shelves)
    row = AdditionList.objects.filter(item=thing).first()
    whole = row.whole() if row and not row.off else None
    if not whole or not whole.members:
        return Shown(linked, row)
    near = _listed(Item.objects.filter(collection__in=list(shelves)), thing, whole).select_related("owner")
    known = {one.pk: one for one in linked}
    known |= {one.pk: one for one in shelve(near, shelves) if one.pk not in known and _fits(one, thing)}
    matched, left_out = whole.matches(known.values()), set(row.left_out)
    adds = thing.collection.role_of(user) in ADDS
    spots = [
        spot_of(user, thing.collection, adds, member, matched.get(at, []), member.key in left_out)
        for at, member in enumerate(whole.members)
    ]
    apart = set(thing.additions.filter(apart=True).values_list("item_id", flat=True))
    had = {one.pk: one for one in linked}
    for spot in spots:
        if spot.state in ("here", "elsewhere"):
            had |= {
                one.pk: one for one in [*spot.items, *spot.others]
                if one.collection_id == thing.collection_id or one.belongs_to in (user, None)
            }  # fmt: skip
    return Shown([one for pk, one in had.items() if pk not in apart], row, spots)


def _listed(items, thing: Item, whole):
    """The things that may be in a source's list."""
    ids = {member.source_id for member in whole.members if member.source_id}
    if platform := thing.data.get("platform"):
        ids |= {f"{number}@{platform}" for number in ids}
    titles = {_without_article(member.title) for member in whole.members}
    return items.filter(Q(source=whole.source, source_id__in=ids) | Q(sort_title__in=titles)).exclude(pk=thing.pk)


@dataclass
class Named:
    """What a thing belongs with: a thing that this person sees, or only its name when it isn't here."""

    title: str
    base: Item | None = None


def bases_of(thing: Item, shelves: dict, *, all_names: bool) -> list[Named]:
    """*all_names* is for whoever may change the thing. Others aren't told of a game that they can't see."""
    if not thing.collection.type.additions:
        return []
    found = []
    for row in thing.belongs_with.filter(apart=False).select_related("base"):
        if not _is_here(row.base):
            found += [Named(row.title)] if all_names else []
        elif row.base.collection_id in shelves:
            row.base.collection = shelves[row.base.collection_id]
            found.append(Named(row.base.title, row.base))
    return found


# ---- asking the sources


def can_ask(thing: Item) -> bool:
    return bool(thing.collection.type.additions) and thing.collection.type.lookup in lookup.kinds_with_additions()


def look_up(thing: Item) -> AdditionList:
    """Asks what was made to go with a thing, and keeps the answer.

    Raises lookup.SourceError when a source can't answer. What it said before then stays."""
    now = timezone.now()
    asked = lookup.Candidate(
        title=thing.title, maker=thing.maker, year=thing.year, source=thing.source, source_id=thing.source_id
    )
    try:
        with connections.asking_as(thing.collection.owner):
            whole = lookup.additions(asked, thing.collection.type.lookup)
    except lookup.SourceError:
        AdditionList.objects.update_or_create(item=thing, defaults={"retry_at": now + timedelta(days=1)})
        raise
    said = {"checked_at": now, "retry_at": None, "source": "", "source_url": "", "members": []}
    if whole:
        said |= {"source": whole.source, "source_url": whole.source_url[:500], "members": whole.as_json()}
    row = AdditionList.objects.update_or_create(item=thing, defaults=said)[0]
    if whole:
        near = [one for one in _listed(_around(thing), thing, whole) if _best(one, [thing])]
        apart = set(thing.additions.values_list("item_id", flat=True))
        for items in whole.matches(near).values():
            for one in items:
                if one.pk not in apart:
                    join(one, thing)
    return row


@jobs.every(minutes=5)
def look_up_additions() -> None:
    """A few games each time: new ones first, then those that were asked about longest ago."""
    from .access import for_a_job
    from .refresh import period

    if (age := period()) is None or not (kinds := lookup.kinds_with_additions()):
        return
    now = timezone.now()
    games = Item.objects.filter(collection__type__lookup__in=kinds, collection__binned_at=None)
    games = games.exclude(collection__type__additions="").exclude(source="")
    # An expansion can have some of its own, but few do, and asking for each would take twice as long.
    games = games.filter(~Exists(Addition.objects.filter(item=OuterRef("pk"), apart=False)))
    new = games.filter(addition_list=None).order_by("-pk")[:AT_A_TIME]
    due = games.filter(addition_list__off=False).exclude(addition_list__retry_at__gt=now)
    due = due.filter(Q(addition_list__checked_at=None) | Q(addition_list__checked_at__lt=now - age))
    failed = 0
    for game in for_a_job([*new, *due.order_by("addition_list__checked_at", "pk")[:AT_A_TIME]][:AT_A_TIME]):
        try:
            look_up(game)
        except lookup.SourceError as exc:
            log.info("additions not looked up: %s", exc)
            failed += 1
        except Exception:
            log.exception("what goes with %s could not be looked up", game.pk)
            AdditionList.objects.update_or_create(item=game, defaults={"retry_at": now + timedelta(days=1)})
        if failed == 3:
            return  # it's likely down, and the rest can wait
