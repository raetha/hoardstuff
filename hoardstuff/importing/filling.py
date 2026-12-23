"""Looks up covers and missing details for things that came from a list, bit by bit.

What the list said stays: details.save() marked it as the person's own word."""

import logging
import re
import time
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from hoardstuff import connections, jobs, lookup
from hoardstuff.inventory import covers, details, identifiers, seasons
from hoardstuff.inventory.models import HERE, Collection, Item

from .models import Unfilled
from .saving import first_maker, simple

log = logging.getLogger(__name__)
LONGEST = 40  # seconds for each turn, so that other work gets its own
MOST_TRIES = 5


def _same_work(item: Item, found) -> bool:
    held = seasons.read(item.data)
    if simple(item.title) != simple(found.title) or held and not found.show:
        return False
    if held or item.box_id and not item.maker and not item.year:
        return True  # a set's year is its season's, and what is in a box may be only a title
    if item.maker and found.maker:
        return first_maker(item.maker) == first_maker(found.maker)
    return bool(item.year and found.year and abs(item.year - found.year) <= 1)


def _look_up(item: Item) -> tuple[lookup.Candidate | None, bool]:
    """What a source has for this very thing, and whether it is about this edition. Raises lookup.SourceError."""
    kind = item.collection.type.lookup
    for known in item.outside_ids.filter(service__in=lookup.asked_again()).exclude(remote_id=""):
        if lookup.ready(known.service):
            return lookup.again(known.service, known.remote_id, kind), True
    # Barcodes of films and games only lead to shop names, and the source for those allows few questions a day.
    if kind == "music" and item.identifier or identifiers.is_isbn(item.identifier):
        found = lookup.find(kind, item.identifier, shops=False)
        if found.certain:
            return lookup.enrich(found.candidates[0]), True
    maker = re.split(r"[,;]", item.maker)[0] if kind in ("books", "music") else ""
    found = lookup.find(kind, lookup.Words(title=item.title, maker=maker))
    if found.problems and not found.candidates:
        raise lookup.SourceError(found.problems[0])
    match = next((one for one in found.candidates if _same_work(item, one)), None)
    if match and (platform := item.data.get("platform")) in match.platforms:
        match = match.on(platform)
    if match and match.show and (held := seasons.read(item.data)):
        match = match.with_seasons(held)
    return match and lookup.enrich(match), kind not in ("books", "music")


def fill(item: Item) -> None:
    """Raises lookup.SourceError when a source can't answer now."""
    found, this_edition = _look_up(item)
    if not found:
        return
    fetched = covers.fetch(found.pictures)
    # The source can take seconds, so only now is the thing read again and changed.
    with transaction.atomic():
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
            covers.take(fresh, found.pictures, fetched)


@jobs.every(minutes=1)
def fill_in() -> None:
    until, busy = time.monotonic() + LONGEST, set()
    here = {f"item__{name}": value for name, value in {**HERE, "collection__binned_at": None}.items()}
    due = Unfilled.objects.filter(not_before__lte=timezone.now(), **here).select_related("user")
    for waiting in due.order_by("pk")[:60]:
        if time.monotonic() > until:
            return
        item = Item.objects.filter(pk=waiting.item_id).first()
        if item is None:  # removed since
            continue
        item.collection = Collection.objects.select_related("type", "owner").get(pk=item.collection_id)
        kind = item.collection.type.lookup
        if kind in busy:
            continue
        try:
            with connections.asking_as(waiting.user):
                fill(item)
            waiting.delete()
            continue
        except lookup.SourceError as exc:
            log.info("%s not looked up: %s", item.pk, exc)
            busy.add(kind)
        except Exception:  # one thing that can't be filled in doesn't keep the rest waiting
            log.exception("%s could not be filled in", item.pk)
        tries = waiting.tries + 1
        if tries < MOST_TRIES:
            later = timezone.now() + timedelta(hours=tries)
            Unfilled.objects.filter(pk=waiting.pk).update(tries=tries, not_before=later)
        else:
            waiting.delete()
