"""Puts records into a collection, and recognises what is there already."""

import re
from collections import defaultdict
from contextlib import suppress
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Q

from hoardstuff.inventory import boxes, covers, details, history, places, removing, seasons, spines
from hoardstuff.inventory.models import Item
from hoardstuff.lists.keeping import Lists, put
from hoardstuff.plugins import Record
from hoardstuff.tracking.models import OutsideId, Personal

MOST_MONEY = 10**8
LONGEST_ID = OutsideId._meta.get_field("remote_id").max_length


def simple(text: str) -> str:
    """For comparing names that people and services write differently."""
    text = re.sub(r"^(the|an?)\s+", "", text.lower().replace("&", "and"))
    return re.sub(r"[\W_]+", "", text)


def first_maker(names: str) -> str:
    return simple(re.split(r"[,;]| and ", names)[0])


def lego_number(data: dict) -> str:
    """A set's number with its version. Boxes leave that out, and then it is the first."""
    number = str(data.get("set_number") or "").strip().lower()
    return f"{number}-1" if number and "-" not in number else number


def ids_of(item: Item) -> dict[str, str]:
    """The numbers other services know a thing by, as far as its own source tells."""
    kind, _, number = item.source_id.partition("/")
    if item.source == "metron" and item.source_id:
        return {"metron": item.source_id.partition("@")[0]}  # whichever cover it has
    if item.source == "discogs" and item.source_id:
        return {"discogs": item.source_id}
    if number_there := lego_number(item.data):
        return {"lego": number_there}
    return {"tmdb": number} if item.source == "tmdb" and kind == "movie" and number else {}


def show_of(item: Item) -> str:
    """The number TMDB knows its series by. Films there have numbers of their own, which can be the same."""
    kind, _, number = item.source_id.partition("/")
    return number.partition("@")[0] if item.source == "tmdb" and kind == "tv" else ""


LET_GO = ~Q(gone="") & Q(binned_at=None)
REMOVED = ~Q(gone="") | Q(binned_at__isnull=False)


class Known:
    """What collections have already. Each thing answers for one record, so two copies in a list stay two.

    *whose* is the person the records are for, None for everyone. When a record says they have a thing, someone
    else's copy of it doesn't answer: theirs is another one.

    *among* is a filter for what to look through instead of what people have now, such as REMOVED or LET_GO."""

    def __init__(self, *shelves, whose=None, among=None):
        self.whose = whose
        self._by_id, self._by_number, self._by_title = defaultdict(list), defaultdict(list), defaultdict(list)
        self._taken = set()
        items = {}
        for shelf in shelves:
            there = shelf.items if among is None else shelf.items(manager="everything").filter(among)
            for item in there.select_related("owner"):
                item.collection = shelf
                items[item.pk] = item
        self.items = list(items.values())
        for item in self.items:
            if item.identifier:
                self._by_number[item.identifier].append(item)
            self._by_title[simple(item.title)].append(item)
            for service, number in ids_of(item).items():
                self._by_id[service, number].append(item)
        for found in OutsideId.objects.filter(item__collection__in=shelves).exclude(remote_id=""):
            if found.item_id in items:
                self._by_id[found.service, found.remote_id].append(items[found.item_id])

    def leave_out(self, taken: set[int]) -> None:
        """Things, by number, that no record is about, since something else says which one they are."""
        self._taken |= taken

    def theirs(self, item: Item) -> bool:
        """Whether it may be the copy that a list of theirs is about."""
        return self.whose is None or item.belongs_to in (self.whose, None)

    def take(self, source: str, record: Record, *, anyones: bool = False, within: int = 0) -> Item | None:
        """The thing a record is about, their own copy before someone else's. *anyones* also takes someone else's
        for a record that says they have it. *within* is the number of the only collection to look in."""
        ways = [
            self._by_id[source, record.source_id[:LONGEST_ID]] if record.source_id else (),
            [item for number in record.ids.items() for item in self._by_id[number]],
            self._by_number[record.identifier] if record.identifier else (),
            [item for item in self._by_title[simple(record.title)] if self._alike(item, record)],
        ]
        found = [item for way in ways for item in sorted(way, key=lambda item: not self.theirs(item))]
        if record.show:  # a series has one number, however many sets of it there are
            found = [item for item in found if seasons.read(item.data) == seasons.read(record.data) != []]
        # A tracker that only says what someone read may well mean a book they borrowed.
        has = record.owned or record.owned is None and record.status is None
        if has and not anyones:
            found = [item for item in found if self.theirs(item)]
        if within:
            found = [item for item in found if item.collection_id == within]
        item = next((item for item in found if item.pk not in self._taken), None)
        if item:
            self._taken.add(item.pk)
        return item

    def twins(self, record: Record) -> list[Item]:
        """The other copies of the same work, such as the DVD beside the Blu-ray, that no record has taken."""
        found = {item.pk: item for number in record.ids.items() for item in self._by_id[number]}
        found = [item for item in found.values() if item.pk not in self._taken]
        self._taken.update(item.pk for item in found)
        return found

    @staticmethod
    def _alike(item: Item, record: Record) -> bool:
        """The same title isn't enough: it may be another edition, or another film of that name."""
        if item.identifier and record.identifier:
            return False
        number = show_of(item) if record.show else ids_of(item).get("tmdb")
        if item.source == "tmdb" and record.ids.get("tmdb") and number != record.ids["tmdb"]:
            return False
        if seasons.read(item.data) != seasons.read(record.data):
            return False
        one, other = lego_number(item.data), lego_number(record.data)
        if one and other and one != other:  # several sets are called Millennium Falcon
            return False
        one, other = item.data.get("format"), record.data.get("format")
        if one and other and one != other:
            return False
        if item.maker and record.maker:
            return first_maker(item.maker) == first_maker(record.maker)
        return not item.year or not record.year or item.year == record.year


@dataclass
class Outcome:
    added: list[Item] = field(default_factory=list)
    known: int = 0
    updated: int = 0  # how many of those had something filled in
    gone: int = 0  # left out, since they were sold, given away or lost here


def _described(known: list, record: Record) -> dict:
    """What a record says a thing is, by path. People's own fields are never filled in."""
    found = {}
    for spec in known:
        if spec.part in ("thing", "details"):
            value = record.data.get(spec.key) if spec.part == "details" else getattr(record, spec.path)
            found[spec.path] = details.tidy(spec, value)
    if not 0 < (found.get("year") or 0) < 3000:
        found["year"] = None
    return found


def _money(amount):
    return amount if amount is not None and 0 <= amount < MOST_MONEY else None


def _copy(record: Record) -> dict:
    """What it says about someone's own copy."""
    return {
        "condition": record.condition if record.condition in Item.Condition.values else "",
        "signed": record.signed, "signed_by": record.signed_by[:200],
        "acquired_on": record.acquired_on, "store": record.store[:120],
        "price": _money(record.price), "notes": record.notes,
        "value": (value := _money(record.value)), "valued_on": record.valued_on if value is not None else None,
    }  # fmt: skip


class _Places:
    """Turns what a list says about where things are into places, making those that are missing."""

    def __init__(self, person):
        self.holder, self.found = places.usual_holder(person), {}

    def of(self, text: str):
        if text not in self.found:
            self.found[text] = places.from_a_list(text, self.holder)
        return self.found[text]


def _add(shelf, record: Record, *, by, owner, kept_in: _Places) -> Item:
    item = Item(collection=shelf, added_by=by, owner=owner, copies=max(1, min(record.copies, 9999)))
    known = details.fields_of(shelf)
    for path, value in {**_described(known, record), **_copy(record)}.items():
        if value is not None:
            details.write(item, path, value)
    if record.location:
        item.place = kept_in.of(record.location)
    details.save(item, before={}, by=by)
    return item


def _fill_blanks(item: Item, record: Record, *, by, kept_in: _Places, theirs: bool) -> bool:
    """Adds what a thing doesn't have yet. What it has is never replaced. What the record says about a copy isn't
    about someone else's, so that only goes on *theirs*."""
    if not item.can_change(by):
        return False
    new = {**_described(details.fields_of(item.collection), record), **(_copy(record) if theirs else {})}
    new = {
        path: value
        for path, value in new.items()
        if value not in (None, "", False) and details.read(item, path) is None
    }
    place = kept_in.of(record.location) if theirs and record.location and not item.place_id else None
    if not new and not place:
        return False
    history.watch(item)
    with details.changing(item, by=by):
        for path, value in new.items():
            details.write(item, path, value)
        item.place = place or item.place
    return True


def _add_cover(item: Item, raw: bytes, *, by) -> None:
    try:
        covers.choose(item, covers.add(item, covers.read(raw), by=by))
    except covers.BadPicture:
        return
    item.save()


def _add_spine(item: Item, raw: bytes) -> None:
    with suppress(covers.BadPicture):
        spines.keep(item, spines.cut(covers.read(raw)), own=True)


def whose_in(shelf, owner):
    """Who a thing with this owner belongs to in a collection, None for everyone."""
    return owner or (None if shelf.joint else shelf.owner)


@transaction.atomic
def bring_in(shelf, records: list[tuple[str, Record]], *, by, owner=None, tagged=False) -> Outcome:
    """Adds the records that aren't in the collection yet, each with the key of the service it came from.

    For the others it fills in what was empty. What *by* thinks of each thing is kept for them alone.
    When they want it *tagged*, its tags become lists of theirs."""
    outcome, known, kept_in = Outcome(), Known(shelf, whose=whose_in(shelf, owner)), _Places(by)
    listed, made, boxed = {}, {}, {}
    past = Known(shelf, whose=whose_in(shelf, owner), among=LET_GO)
    for source, record in records:
        item = None if record.gone else known.take(source, record)
        if not item and past.take(source, record):
            outcome.gone += 1
            continue
        if item:
            outcome.known += 1
            outcome.updated += _fill_blanks(item, record, by=by, kept_in=kept_in, theirs=known.theirs(item))
        else:
            item = _add(shelf, record, by=by, owner=owner, kept_in=kept_in)
            outcome.added.append(item)
            if record.box:
                boxed.setdefault(record.box, []).append(item)
            if record.gone in Item.Gone.values:
                removing.let_go(
                    item, record.gone, on=record.gone_on, to=record.gone_to[:120], got=_money(record.gone_for)
                )
        if record.key:
            made[record.key] = item
        if record.cover and not item.cover and item.can_change(by):
            _add_cover(item, record.cover, by=by)
        if record.spine and not item.spine and item.can_change(by):
            _add_spine(item, record.spine)
        if record.source_id:
            number = {"remote_id": record.source_id[:LONGEST_ID]}
            OutsideId.objects.update_or_create(item=item, service=source, user=by, defaults=number)
        for tag in record.tags if tagged else ():
            listed.setdefault(tag, []).append(item.pk)
        mine = Personal.objects.filter(item=item, user=by).first() or Personal(item=item, user=by)
        if mine.take(record):
            mine.save()
    for key, items in boxed.items():
        if (box := made.get(key)) and box.can_change(by):
            boxes.fill(box, items, by=by)
    lists = Lists(by)
    for tag, items in listed.items():
        if found := lists.named(tag):
            put(found, items)
    return outcome
