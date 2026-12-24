"""Bringing an export back in the background, since the pictures of a large one take many minutes.

It runs in a thread of the web process. When that is stopped halfway, a job starts it again, and restoring.py then
finds what it did before."""

import logging
import threading
import time
from datetime import timedelta

from django.db import connection
from django.db.models import F, Q
from django.utils import timezone

from hoardstuff import jobs
from hoardstuff.plugins import BadFile

from .models import Restoring
from .reading import Export
from .restoring import Restorer, Stopped

log = logging.getLogger(__name__)
SILENT = timedelta(minutes=10)  # without getting further, before it counts as cut off
EVERY = 2  # seconds between saying how far it is
MOST_TRIES = 5


def begin(waiting: Restoring) -> None:
    threading.Thread(target=_in_a_thread, args=[waiting.pk], name="bring back", daemon=True).start()


def _in_a_thread(pk) -> None:
    try:
        run(pk)
    except Exception:
        log.exception("bringing an export back was cut off")  # carry_on() takes it from there
    finally:
        connection.close()


def _claim(pk) -> bool:
    """Whether it is this thread that does it."""
    silent = Q(beat_at=None) | Q(beat_at__lt=timezone.now() - SILENT)
    waiting = Restoring.objects.filter(silent, pk=pk, asked__isnull=False, outcome__isnull=True)
    return bool(waiting.update(beat_at=timezone.now(), tries=F("tries") + 1))


def run(pk) -> None:
    if not _claim(pk):
        return
    waiting = Restoring.objects.select_related("user").get(pk=pk)
    said = time.monotonic()

    def tell(done: int, made: dict) -> None:
        nonlocal said
        started = len(made) != len(waiting.made)
        if not started and time.monotonic() - said < EVERY:
            return
        said, waiting.made = time.monotonic(), dict(made)
        if not Restoring.objects.filter(pk=pk).update(done=done, made=made, beat_at=timezone.now()):
            raise Stopped

    outcome = {"problem": "stopped"}
    if waiting.tries <= MOST_TRIES:
        try:
            with Export(waiting.path) as export:
                asked = waiting.asked
                work = Restorer(
                    export, waiting.user, asked["into"], share=asked["share"], settings=asked.get("settings", False),
                    made=dict(waiting.made), tell=tell,
                )  # fmt: skip
                Restoring.objects.filter(pk=pk).update(total=work.total)
                outcome = work.run()
        except Stopped:
            return
        except BadFile, FileNotFoundError:
            log.exception("an export can't be read any more")
    Restoring.objects.filter(pk=pk).update(outcome=outcome, beat_at=timezone.now())


@jobs.every(minutes=5)
def carry_on() -> None:
    """Takes up what a restart cut off."""
    silent = Restoring.objects.filter(asked__isnull=False, outcome__isnull=True, beat_at__lt=timezone.now() - SILENT)
    for waiting in silent[:3]:
        begin(waiting)
