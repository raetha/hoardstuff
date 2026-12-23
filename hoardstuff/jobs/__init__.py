"""Work that happens by itself. Decorate a function with @every, in a module its app loads when it starts.

It runs in a thread of the web process, so there is no second process to look after and it shares the
process's cache. With several workers the database decides which one takes a turn."""

import logging
import threading
from collections.abc import Callable
from datetime import timedelta

log = logging.getLogger(__name__)
JOBS: dict[str, tuple[timedelta, Callable]] = {}
CHECK = 60  # seconds between looking for work
# A run that was cut off, by a restart say, is taken over after this long. Keep runs well under it.
LONGEST = timedelta(hours=1)


def every(*, minutes: int):
    def register(work: Callable) -> Callable:
        JOBS[work.__name__] = (timedelta(minutes=minutes), work)
        return work

    return register


def _claim(name: str, now) -> bool:
    """Takes a job that is due, unless another worker was first."""
    from .models import Job

    Job.objects.get_or_create(name=name, defaults={"due_at": now})
    return bool(Job.objects.filter(name=name, due_at__lte=now).update(due_at=now + LONGEST, started_at=now))


def run_due() -> None:
    from django.utils import timezone

    from hoardstuff import clock

    from .models import Job

    clock.set_for(None)
    for name, (interval, work) in JOBS.items():
        if not _claim(name, timezone.now()):
            continue
        problem = ""
        try:
            work()
        except Exception as exc:
            log.exception("%s failed", name)
            problem = type(exc).__name__
        now = timezone.now()
        Job.objects.filter(name=name).update(due_at=now + interval, finished_at=now, problem=problem)


def _loop(stop: threading.Event) -> None:
    from django.db import close_old_connections

    while not stop.wait(CHECK):
        close_old_connections()
        try:
            run_due()
        except Exception:
            log.exception("could not look for work")
        close_old_connections()


def start() -> threading.Event:
    """Starts looking for work. Setting what it returns stops that."""
    stop = threading.Event()
    threading.Thread(target=_loop, args=[stop], name="jobs", daemon=True).start()
    return stop
