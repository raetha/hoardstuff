"""Fetches the picture and last details of a wish after it was added, so that the page doesn't wait for a source.

It is noted on the wish itself, so that a job does it when the server stops halfway, or tries again later."""

import logging
from dataclasses import asdict, replace
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from hoardstuff import connections, jobs, lookup
from hoardstuff.inventory import covers

from .models import Wish

log = logging.getLogger(__name__)
HEAD_START = timedelta(minutes=5)  # for what is fetched at once, before the job thinks it was forgotten
MOST_TRIES = 5
AT_A_TIME = 20


def expect(wish: Wish) -> None:
    """Notes on a wish that isn't saved yet that there is more to fetch."""
    wish.ask_at, wish.ask_tries = timezone.now() + HEAD_START, 0


def soon(wish: Wish) -> None:
    jobs.soon(_arrive, wish.pk)


def _arrive(pk: int) -> None:
    wish = Wish.objects.select_related("list__owner").filter(pk=pk).exclude(ask_at=None).first()
    if wish is None:  # removed since
        return
    try:
        with connections.asking_as(wish.list.owner):
            _fetch(wish)
    except Exception as exc:  # one that can't be had doesn't keep the rest waiting
        if isinstance(exc, lookup.SourceError | covers.NotNow):
            log.info("wish %s has no picture yet: %s", pk, exc)
        else:
            log.exception("the picture of wish %s could not be fetched", pk)
        tries = wish.ask_tries + 1
        again = timezone.now() + timedelta(hours=tries) if tries < MOST_TRIES else None
        Wish.objects.filter(pk=pk).update(ask_tries=tries, ask_at=again)


def _fetch(wish: Wish) -> None:
    """Raises when not all of it could be had, after saving what could."""
    before, found, problem, fetched = wish.candidate, None, None, None
    if before:
        found = replace(before, data=dict(before.data))  # a source adds to it
        try:
            found = lookup.enrich(found, sure=True)
        except lookup.SourceError as exc:
            problem = exc
        try:
            fetched = covers.fetch(found.pictures, sure=True) if not wish.cover else None
        except covers.NotNow as exc:
            problem = problem or exc
    # Its files are written first, since that takes a small machine a second and others may want to change something.
    name, color = (covers.keep(fetched[1])[0], covers.spine_color(fetched[1])) if fetched else ("", "")
    try:
        with transaction.atomic():
            fresh = Wish.objects.select_for_update().filter(pk=wish.pk).first()
            if fresh and fresh.found == wish.found:  # still the same thing
                _take(fresh, before, found)
                if name and not fresh.cover:
                    fresh.cover, fresh.cover_color, name = name, color, ""
                if not problem:
                    fresh.ask_at, fresh.ask_tries = None, 0
                fresh.save()
            elif fresh:
                Wish.objects.filter(pk=wish.pk).update(ask_at=None)
    finally:
        if name:  # nothing took it
            covers.remove(name)
    if problem:
        raise problem


def _take(wish: Wish, before, found) -> None:
    """What the source knows more now. What someone typed meanwhile stays."""
    if not found:
        return
    for field, was, now in (
        ("title", before.called[:300], found.called[:300]),
        ("maker", before.maker[:300], found.maker[:300]),
        ("year", before.year, found.year),
        ("identifier", before.identifier[:60], found.identifier[:60]),
    ):
        if now and getattr(wish, field) == was:
            setattr(wish, field, now)
    wish.found = asdict(found)


@jobs.every(minutes=5, of="wish-lists")
def fetch_wishes() -> None:
    """What was cut off, or is due to be tried again."""
    due = Wish.objects.filter(ask_at__lte=timezone.now(), got_at=None, list__owner__is_active=True)
    for pk in due.order_by("ask_at", "pk").values_list("pk", flat=True)[:AT_A_TIME]:
        _arrive(pk)
