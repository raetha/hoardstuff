"""Work that happens by itself. Decorate a function with @every, in a module its app loads when it starts.

It runs in a thread of the web process, so there is no second process to look after and it shares the
process's cache. With several workers the database decides which one takes a turn.

soon() is for what a page starts and doesn't wait for."""

import logging
import queue
import threading
from collections.abc import Callable
from datetime import timedelta

from django.db import transaction

log = logging.getLogger(__name__)
JOBS: dict[str, tuple[timedelta, Callable]] = {}
OF: dict[str, str] = {}  # the feature that a job is part of, by the job's name
# What else gives jobs, by name, and only knows them once HoardStuff runs: those of plugins.
MORE: list[Callable[[], dict[str, tuple[timedelta, Callable]]]] = []
CHECK = 60  # seconds between looking for work
# A run that was cut off, by a restart say, is taken over after this long. Keep runs well under it.
LONGEST = timedelta(hours=1)

_asked = queue.SimpleQueue()
_starting = threading.Lock()
_helper: threading.Thread | None = None


def every(*, minutes: int, of: str = ""):
    """*of* names the feature that it is part of (extras/). While that is off, the job waits."""

    def register(work: Callable) -> Callable:
        JOBS[work.__name__] = (timedelta(minutes=minutes), work)
        if of:
            OF[work.__name__] = of
        return work

    return register


def _claim(name: str, now) -> bool:
    """Takes a job that is due, unless another worker was first."""
    from .models import Job

    Job.objects.get_or_create(name=name, defaults={"due_at": now})
    return bool(Job.objects.filter(name=name, due_at__lte=now).update(due_at=now + LONGEST, started_at=now))


def run_due() -> None:
    from django.utils import timezone

    from hoardstuff import clock, extras

    from .models import Job

    clock.set_for(None)
    for name, (interval, work) in {**JOBS, **{name: job for more in MORE for name, job in more().items()}}.items():
        if name in OF and not extras.is_on(OF[name]) or not _claim(name, timezone.now()):
            continue
        problem = ""
        try:
            work()
        except Exception as exc:
            log.exception("%s failed", name)
            problem = type(exc).__name__
        now = timezone.now()
        Job.objects.filter(name=name).update(due_at=now + interval, finished_at=now, problem=problem)


def _help() -> None:
    from django.db import close_old_connections

    from hoardstuff import clock

    while True:
        work, given = _asked.get()
        close_old_connections()
        clock.set_for(None)
        try:
            work(*given)
        except Exception:
            log.exception("%s failed", work.__name__)
        close_old_connections()


def soon(work: Callable, *given) -> None:
    """Does something as soon as it can, without keeping the page that asks for it waiting. One thing at a time, so
    that a small machine still answers pages meanwhile.

    A restart forgets what was still to be done, so note in the database what must not be lost."""
    transaction.on_commit(lambda: _begin(work, given))  # which is at once, unless what it is about isn't saved yet


def _begin(work: Callable, given: tuple) -> None:
    global _helper
    _asked.put((work, given))
    with _starting:
        if _helper is None or not _helper.is_alive():
            _helper = threading.Thread(target=_help, name="soon", daemon=True)
            _helper.start()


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
