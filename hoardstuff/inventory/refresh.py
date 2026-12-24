"""Asks each thing's source again from time to time, and takes over what is new."""

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from hoardstuff import connections, jobs, lookup, siteconfig

from . import covers, details
from .access import for_a_job
from .models import Item

log = logging.getLogger(__name__)
AT_A_TIME = 20


def refresh(item: Item) -> bool:
    """Brings one thing up to date with its source, and says whether anything changed.

    Raises lookup.SourceError when the source can't answer."""
    with connections.asking_as(item.collection.owner):
        found = lookup.again(item.source, item.source_id, item.collection.type.lookup)
    urls = found.pictures if found else []
    fetched = covers.fetch(urls) if covers.lacks(item, urls) else None
    with covers.stored(fetched) as cover, transaction.atomic():
        if not (fresh := _still(item)):
            return False
        seen = fresh.changes.count()
        with details.changing(fresh, source=fresh.source):
            fresh.checked_at, fresh.retry_at = timezone.now(), None
            if found:
                details.take(fresh, found)
                covers.take(fresh, urls, cover)
        return fresh.changes.count() > seen


def _still(item: Item) -> Item | None:
    """The thing as it is now, to change it, unless it is gone or comes from elsewhere by now. A source can take
    seconds to answer, so it is only read again after that."""
    fresh = Item.objects.select_for_update().filter(pk=item.pk, source=item.source, source_id=item.source_id).first()
    if fresh:
        fresh.collection = item.collection
    return fresh


def complete(item: Item, found: lookup.Candidate) -> None:
    """Gives a thing that was just added its last details and its cover. *found* is the result that someone picked.

    Raises lookup.SourceError when not all of it could be had, after saving what could. This is still part of adding
    it, so it leaves no line in the history."""
    problem = None
    try:
        found = lookup.enrich(found, sure=True)
    except lookup.SourceError as exc:
        problem = exc
    urls, fetched = found.pictures, None
    try:
        fetched = covers.fetch(urls, sure=True) if covers.lacks(item, urls) else None
    except covers.NotNow as exc:
        problem = problem or lookup.SourceError(str(exc))
    with covers.stored(fetched) as cover, transaction.atomic():
        if fresh := _still(item):
            details.take(fresh, found)
            covers.take(fresh, urls, cover)
            fresh.save()
    if problem:
        raise problem


def period() -> timedelta | None:
    """How old details may get before their source is asked again. None is never."""
    return siteconfig.days("refresh_days", 30)


@jobs.every(minutes=5)
def refresh_details() -> None:
    """A few things each time, the longest unchecked first, so no source is asked too much at once."""
    if (age := period()) is None:
        return
    now = timezone.now()
    due = Item.objects.filter(source__in=lookup.asked_again(), checked_at__lt=now - age).exclude(retry_at__gt=now)
    due = due.filter(collection__binned_at=None)
    failed = set()
    for item in for_a_job(due.order_by("checked_at", "pk")[:AT_A_TIME]):
        if item.source in failed:
            continue
        try:
            refresh(item)
        except lookup.SourceError as exc:
            log.info("details not refreshed: %s", exc)
            failed.add(item.source)
        except Exception:  # one thing that can't be brought up to date doesn't keep the rest waiting
            log.exception("%s could not be refreshed", item.pk)
        else:
            continue
        Item.objects.filter(pk=item.pk).update(retry_at=now + timedelta(days=1))
