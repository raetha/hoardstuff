"""What is missing from a series: what someone has, laid out beside all there is.

A source says what is in a series (lookup.whole_series), and that is kept for each collection by itself: two
series can have one name, and each collection's owner has keys of their own. Which things are had isn't kept. It
is worked out when a page asks, among the things that person may see, so it is right as soon as something is added,
moved or shared."""

import logging
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import timedelta

from django.db.models import Exists, F, OuterRef, Q
from django.utils import timezone
from django.utils.translation import gettext as _

from hoardstuff import connections, jobs, lookup
from hoardstuff.lookup.series import plain_title

from . import looks
from .access import shelve, shelves_of
from .models import ADDS, Collection, Item, Series, _without_article
from .refresh import period

log = logging.getLogger(__name__)
AT_A_TIME = 10
IN_ORDER = ["series_key", F("series_place").asc(nulls_last=True), "year", "sort_title", "pk"]
ASKED_ABOUT = 5  # things that a source is told of, to find the right series by


@dataclass
class Spot:
    """One place in a series: what belongs there, and who has it."""

    member: lookup.Member | None  # None for a thing that the source doesn't list
    items: list = field(default_factory=list)  # in this collection
    others: list = field(default_factory=list)  # in others that the person looking can see
    state: str = "here"  # here, elsewhere, missing, coming, beside or left

    @property
    def title(self) -> str:
        return self.items[0].title if self.items else self.member.title


@dataclass
class Gap:
    """What stands on the shelf where things are missing: one of them, or several in a row."""

    look: looks.Look
    title: str
    count: int = 1


@dataclass
class Layout:
    key: str
    name: str
    row: Series | None  # what a source said, if one was asked
    listed: bool  # whether a source lists it. Otherwise the numbers tell what is missing, if anything does
    spots: list[Spot]

    def of(self, *states: str) -> list[Spot]:
        return [spot for spot in self.spots if spot.state in states and spot.member]

    @property
    def counted(self) -> list[Spot]:
        return [spot for spot in self.of("here", "elsewhere", "missing") if not spot.member.beside]

    @property
    def total(self) -> int:
        return len(self.counted)

    @property
    def missing(self) -> int:
        return len(self.of("missing"))

    @property
    def had(self) -> int:
        return self.total - self.missing

    def on_shelf(self, shelf, together: int = 2) -> list:
        """The things here in order, with gaps between them for what is missing. More than *together* in a row
        are one gap."""
        found, run = [], []

        def close():
            if len(run) > together:
                blank = Item(collection=shelf, title=_("%(total)s missing") % {"total": len(run)})
                found.append(Gap(replace(looks.of(blank), width=38), blank.title, len(run)))
            else:
                found.extend(
                    Gap(looks.of(Item(collection=shelf, title=s.member.title, maker=s.member.maker)), s.member.title)
                    for s in run
                )
            run.clear()

        for spot in self.spots:
            if spot.state == "missing":
                run.append(spot)
            elif spot.items:
                close()
                found.extend(spot.items)
        close()
        return found


def lay_out(user, shelf, keys, shelves: dict | None = None) -> dict[str, Layout]:
    """These series in one collection, by their series_key, as far as this person may know. *shelves* are the
    collections of its type that they see, when they are fetched already."""
    from hoardstuff.lending import loans

    rows = {row.series_key: row for row in shelf.series.filter(series_key__in=keys)}
    if shelves is None:
        shelves = shelves_of(user, type=shelf.type_id) | {shelf.pk: shelf}
    listed = {key: row.whole() for key, row in rows.items() if not row.off}
    wanted = Q(series_key__in=keys)
    for whole in listed.values():
        wanted |= Q(sort_title__in={_without_article(member.title) for member in whole.members})
        wanted |= Q(source=whole.source, source_id__in={member.source_id for member in whole.members})
    near = Item.objects.filter(wanted, collection__in=list(shelves)).select_related("owner")
    near = shelve(near.defer("search_text", "private_text").order_by("year", "sort_title", "pk"), shelves)
    by_title, by_key = defaultdict(list), defaultdict(list)
    for item in near:
        by_title[plain_title(item.title)].append(item)
        by_key[item.series_key].append(item)
    loans.tell(user, *near)
    return {
        key: _one(user, shelf, key, rows.get(key), listed.get(key), by_key, by_title)
        for key in keys
        if any(item.collection_id == shelf.pk for item in by_key[key]) or key in rows
    }


def _one(user, shelf, key: str, row, whole, by_key: dict, by_title: dict) -> Layout:
    here = [item for item in by_key[key] if item.collection_id == shelf.pk]
    name = here[0].series if here else row.name
    is_listed = bool(whole and whole.members)
    if not is_listed:
        off = row and row.off
        whole = None if off else lookup.numbers_between(name, [item.series_number for item in here])
        if whole and shelf.type.series_label == "Set" and len(whole.matches(here)) * 2 < len(whole.members):
            whole = None  # a few cards of a set of hundreds: most people don't mean to have them all
        whole = whole or lookup.WholeSeries(name)
    whole.name = name
    near = {item.pk: item for item in by_key[key]}
    for member in whole.members:
        near |= {item.pk: item for item in by_title.get(plain_title(member.title), [])}
    if whole.source:
        ids = {member.source_id for member in whole.members}
        for items in by_title.values():
            near |= {i.pk: i for i in items if i.source == whole.source and i.source_id in ids}
    matched = whole.matches(near.values())
    left_out = set(row.left_out) if row else set()
    adds = shelf.role_of(user) in ADDS
    spots = [
        spot_of(user, shelf, adds, member, matched.get(at, []), member.key in left_out)
        for at, member in enumerate(whole.members)
    ]
    placed = {item.pk for spot in spots for item in spot.items}
    for item in here:
        if item.pk not in placed:
            spots.insert(_place_for(item, spots), Spot(None, [item]))
    return Layout(key, name, row, is_listed, spots)


def spot_of(user, shelf, adds: bool, member, things: list, left_out: bool) -> Spot:
    """Who has *member*, of the *things* that fit it. Coin books ask this too: see slots.py."""
    items = [item for item in things if item.collection_id == shelf.pk]
    others = [item for item in things if item.collection_id != shelf.pk]
    # Someone who only looks at a friend's collection wants to know what the friend lacks.
    had = adds and any(item.belongs_to in (user, None) for item in others)
    if items:
        state = "here"
    elif had:
        state = "elsewhere"
    elif left_out:
        state = "left"
    elif member.beside:
        state = "beside"
    else:
        state = "coming" if member.coming else "missing"
    return Spot(member, items, others, state)


def _place_for(item, spots: list[Spot]) -> int:
    """Where a thing that the source doesn't list goes: by its number, or else by its year."""

    def after(spot: Spot) -> bool:
        place = spot.member.place if spot.member else spot.items[0].series_place
        year = spot.member.year if spot.member else spot.items[0].year
        if item.series_place is not None and place is not None:
            return place > item.series_place
        return item.series_place is None and bool(item.year and year and year > item.year)

    return next((at for at, spot in enumerate(spots) if after(spot)), len(spots))


# ---- asking the sources


def can_ask(shelf) -> bool:
    return shelf.type.lookup in lookup.kinds_with_series()


def look_up(shelf, key: str) -> Series | None:
    """Asks what is in a series, and keeps the answer. None when nothing in the collection is in it any more.

    Raises lookup.SourceError when a source can't answer. What it said before then stays."""
    things = list(shelf.items.filter(series_key=key).order_by("source", "pk")[: ASKED_ABOUT * 4])
    if not things:
        return None
    # One of each work, and first those that a source gave a number to.
    works = {thing.work_key or thing.pk: thing for thing in reversed(sorted(things, key=lambda t: not t.source_id))}
    asked = [
        lookup.Candidate(
            title=t.title, maker=t.maker, year=t.year, source=t.source, source_id=t.source_id, series=t.series,
            series_number=t.series_number,
        )
        for t in list(reversed(works.values()))[:ASKED_ABOUT]
    ]  # fmt: skip
    now = timezone.now()
    try:
        with connections.asking_as(shelf.owner):
            whole = lookup.whole_series(things[0].series, asked, shelf.type.lookup)
    except lookup.SourceError:
        later = {"retry_at": now + timedelta(days=1)}
        shelf.series.update_or_create(
            series_key=key, defaults=later, create_defaults=later | {"name": things[0].series}
        )
        raise
    said = {
        "name": things[0].series,
        "checked_at": now,
        "retry_at": None,
        "source": "",
        "source_url": "",
        "members": [],
    }
    if whole:
        said |= {"source": whole.source, "source_url": whole.source_url[:500], "members": whole.as_json()}
    return shelf.series.update_or_create(series_key=key, defaults=said)[0]


@jobs.every(minutes=5)
def look_up_series() -> None:
    """A few series each time: new ones first, then those that were asked about longest ago."""
    if (age := period()) is None:
        return
    now = timezone.now()
    inside = Item.objects.filter(collection=OuterRef("collection"), series_key=OuterRef("series_key"))
    Series.objects.filter(~Exists(inside), off=False, left_out=[]).delete()
    known = Series.objects.filter(collection=OuterRef("collection"), series_key=OuterRef("series_key"))
    kinds = lookup.kinds_with_series()
    new = Item.objects.filter(~Exists(known), collection__type__lookup__in=kinds).exclude(series_key="").order_by()
    due = Series.objects.filter(Exists(inside), off=False, collection__type__lookup__in=kinds)
    due = due.filter(Q(checked_at=None) | Q(checked_at__lt=now - age)).exclude(retry_at__gt=now)
    waiting = [
        *new.values_list("collection_id", "series_key").distinct()[:AT_A_TIME],
        *due.order_by("checked_at", "pk").values_list("collection_id", "series_key")[:AT_A_TIME],
    ]
    failed = 0
    for collection, key in waiting[:AT_A_TIME]:
        try:
            look_up(Collection.objects.select_related("type", "owner").get(pk=collection), key)
        except lookup.SourceError as exc:
            log.info("series not looked up: %s", exc)
            failed += 1
        except Exception:
            log.exception("a series in collection %s could not be looked up", collection)
            Series.objects.update_or_create(
                collection_id=collection, series_key=key, defaults={"retry_at": now + timedelta(days=1)}
            )
        if failed == 3:
            return  # it's likely down, and the rest can wait
