"""Looks up covers and missing details: at once for what someone just added, bit by bit for what came from a list.

What a list said stays: details.save() marked it as the person's own word."""

import logging
import re
import time
from dataclasses import asdict, replace
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from hoardstuff import connections, jobs, lookup
from hoardstuff.inventory import covers, details, identifiers, seasons, values
from hoardstuff.inventory.access import for_a_job
from hoardstuff.inventory.models import HERE, Item
from hoardstuff.inventory.refresh import complete, refresh

from .models import Unfilled
from .saving import first_maker, simple

log = logging.getLogger(__name__)
LONGEST = 40  # seconds for each turn, so that other work gets its own
HEAD_START = timedelta(minutes=5)  # for what is fetched at once, before the job thinks it was forgotten


def _same_work(item: Item, found) -> bool:
    held = seasons.read(item.data)
    if simple(item.title) != simple(found.title) or held and not found.show:
        return False
    if held or item.box_id and not item.maker and not item.year:
        return True  # a set's year is its season's, and what is in a box may be only a title
    if item.maker and found.maker:
        return first_maker(item.maker) == first_maker(found.maker)
    return bool(item.year and found.year and abs(item.year - found.year) <= 1)


def _words(item: Item) -> lookup.Words:
    has = item.collection.type.has
    if has.editions == "printings":
        return lookup.Words(title=item.title, maker=item.maker, publisher=item.series, number=item.series_number)
    if has.set_number and (number := item.data.get("set_number")):
        return lookup.Words(number=number)
    if has.issues and item.series and "#" in item.title:
        return lookup.Words(title=item.series, number=item.series_number)
    maker = re.split(r"[,;]", item.maker)[0] if has.one_maker else ""
    return lookup.Words(title=item.title, maker=maker)


def _match(item: Item, candidates) -> tuple[lookup.Candidate | None, bool]:
    """The result that is this thing, and whether it is about this edition."""
    has = item.collection.type.has
    if has.set_number and (number := item.data.get("set_number")):
        # Its number says it all, and a list may call it something else. Without a dash it is the usual version.
        return next((one for one in candidates if one.source_id in (number, f"{number}-1")), None), True
    if has.issues:
        # The series says it when it has its year in it. Without one, only a single run may have this issue.
        named = [one for one in candidates if simple(one.title) == simple(item.title)]
        sure = [one for one in named if one.series == item.series or _same_work(item, one)]
        return next(iter(sure or (named if len(named) == 1 else [])), None), True
    same = [one for one in candidates if _same_work(item, one)]
    if seasons.read(item.data):
        same.sort(key=lambda one: one.year != item.year)  # there can be two series of that name
    if has.editions == "printings":
        # A card is one of many printings, so what was said about its set has to leave only one.
        told = [one for one in same if one.series_number]
        if (item.series or item.series_number) and len(told) == 1:
            return told[0], True
        return next(iter(same), None), False
    return next(iter(same), None), not has.one_maker


def _look_up(item: Item) -> tuple[lookup.Candidate | None, bool]:
    """What a source has for this very thing, and whether it is about this edition. Raises lookup.SourceError."""
    kind = item.collection.type.lookup
    for known in item.outside_ids.exclude(remote_id=""):
        source = lookup.details_from(known.service)
        if source and lookup.ready(source):
            return lookup.again(source, known.remote_id, kind), True
    # Barcodes of films and games only lead to shop names, and the source for those allows few questions a day.
    if item.collection.type.has.barcodes and item.identifier or identifiers.is_isbn(item.identifier):
        found = lookup.find(kind, item.identifier, shops=False)
        if found.certain:
            return lookup.enrich(found.candidates[0]), True
    found = lookup.find(kind, _words(item))
    if found.problems and not found.candidates:
        raise lookup.SourceError(found.problems[0])
    match, this_edition = _match(item, found.candidates)
    if match and (platform := item.data.get("platform")) in match.platforms:
        match = match.on(platform)
    if match and match.show and (held := seasons.read(item.data)):
        match = match.with_seasons(held)
    return match and lookup.enrich(match), this_edition


def fill(item: Item, picked: dict | None = None) -> None:
    """Raises lookup.SourceError when a source can't answer now. *picked* is the result it was added from."""
    if picked:
        complete(item, lookup.Candidate(**picked))
        return
    if item.source:  # it came back from an export without its pictures
        refresh(item)
        return
    found, this_edition = _look_up(item)
    if not found:
        return
    if item.collection.type.has.issues and item.data.get("format") == "Digital":
        found = replace(found, identifier="")  # the barcode is on the paper one
    fetched = covers.fetch(found.pictures)
    # The source can take seconds, so only now is the thing read again and changed.
    with covers.stored(fetched) as cover, transaction.atomic():
        fresh = Item.objects.select_for_update().filter(pk=item.pk, source="").first()
        if fresh is None:
            return
        fresh.collection = item.collection
        with details.changing(fresh, source=found.source):
            if this_edition:
                details.take(fresh, found)
            else:
                known = {spec.path: spec for spec in details.fields_of(fresh.collection)}
                # The rest of a result that was found by title may be about another edition.
                same = [f"data.{spec['key']}" for spec in fresh.collection.type.fields if spec.get("work")]
                for path in same:
                    if details.read(fresh, path) is None:
                        details.write(fresh, path, details.tidy(known[path], found.data.get(known[path].key)))
            if this_edition or item.collection.type.has.editions != "printings":  # another printing looks different
                covers.take(fresh, found.pictures, cover)


def look_up(waiting: Unfilled, item: Item, *, price: bool = False) -> Exception | None:
    """Fetches what a thing still lacks, and its *price* once its details are known. What went wrong comes back, and
    then it is tried again later."""
    try:
        with connections.asking_as(waiting.user):
            fill(item, waiting.found)
        if price:
            values.ask_if_due(item.pk)  # before it is said that all is here
    except lookup.SourceError as exc:
        log.info("%s not looked up: %s", item.pk, exc)
        problem = exc
    except Exception as exc:  # one thing that can't be filled in doesn't keep the rest waiting
        log.exception("%s could not be filled in", item.pk)
        problem = exc
    else:
        waiting.delete()
        return None
    tries = waiting.tries + 1
    Unfilled.objects.filter(pk=waiting.pk).update(tries=tries, not_before=timezone.now() + timedelta(hours=tries))
    return problem


def _item_of(waiting: Unfilled) -> Item | None:
    return next(iter(for_a_job(Item.objects.filter(pk=waiting.item_id))), None)


def complete_soon(item: Item, found: lookup.Candidate, *, by) -> None:
    """Fetches the last details, the cover and the price of a thing that was just added, after the page has answered.
    It is noted too, so that the job does it when that is cut off."""
    begin = timezone.now() + HEAD_START
    waiting = Unfilled.objects.create(item=item, user=by, found=asdict(found), not_before=begin)
    jobs.soon(_complete, waiting.pk)


def _complete(pk: int) -> None:
    waiting = Unfilled.objects.select_related("user").filter(pk=pk).first()
    if waiting and (item := _item_of(waiting)):
        look_up(waiting, item, price=True)


@jobs.every(minutes=1)
def fill_in() -> None:
    until, busy = time.monotonic() + LONGEST, set()
    here = {f"item__{name}": value for name, value in {**HERE, "collection__binned_at": None}.items()}
    due = Unfilled.objects.filter(not_before__lte=timezone.now(), tries__lt=Unfilled.MOST_TRIES, **here)
    for waiting in due.select_related("user").order_by("pk")[:60]:
        if time.monotonic() > until:
            return
        item = _item_of(waiting)
        if item is None:  # removed since
            continue
        kind = item.collection.type.lookup
        if kind not in busy and isinstance(look_up(waiting, item), lookup.SourceError):
            busy.add(kind)
