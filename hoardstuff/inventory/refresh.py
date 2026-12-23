"""Asks each thing's source again from time to time, and takes over what is new."""

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from hoardstuff import connections, jobs, lookup, siteconfig

from . import covers, details
from .models import Collection, Item

log = logging.getLogger(__name__)
AT_A_TIME = 20


def refresh(item: Item) -> bool:
    """Brings one thing up to date with its source, and says whether anything changed.

    Raises lookup.SourceError when the source can't answer."""
    with connections.asking_as(item.collection.owner):
        found = lookup.again(item.source, item.source_id, item.collection.type.lookup)
    urls = found.pictures if found else []
    fetched = None
    if urls and (item.synced.get("cover") != urls[0] or not covers.the_sources(item)):
        fetched = covers.fetch(urls)
    # The source can take seconds, so only now is the thing read again and changed.
    with transaction.atomic():
        fresh = Item.objects.select_for_update().filter(pk=item.pk).first()
        if fresh is None or (fresh.source, fresh.source_id) != (item.source, item.source_id):
            return False
        fresh.collection = item.collection
        seen = fresh.changes.count()
        with details.changing(fresh, source=fresh.source):
            fresh.checked_at, fresh.retry_at = timezone.now(), None
            if found:
                details.take(fresh, found)
                covers.take(fresh, urls, fetched)
        return fresh.changes.count() > seen


def period() -> timedelta | None:
    """How old details may get before their source is asked again. None is never."""
    days = siteconfig.get("refresh_days")
    days = int(days) if days.isdecimal() else 30
    return timedelta(days=min(days, 3650)) if days else None


@jobs.every(minutes=5)
def refresh_details() -> None:
    """A few things each time, the longest unchecked first, so no source is asked too much at once."""
    if (age := period()) is None:
        return
    now = timezone.now()
    due = Item.objects.filter(source__in=lookup.asked_again(), checked_at__lt=now - age).exclude(retry_at__gt=now)
    due = due.filter(collection__binned_at=None)
    failed = set()
    for item in due.order_by("checked_at", "pk")[:AT_A_TIME]:
        if item.source in failed:
            continue
        item.collection = Collection.objects.select_related("type", "owner").get(pk=item.collection_id)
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
