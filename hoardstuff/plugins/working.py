"""The jobs of plugins: what they do by themselves, for nobody in particular.

A plugin's `jobs` say how often. Each run is kept short, and asks only the websites that its plugin.json names, through
lookup/http.py as every service does. What it finds out goes to bundles/learning.py, and nowhere else: a job changes
nothing that people have."""

import time
from collections import Counter
from collections.abc import Callable, Hashable, Iterable
from datetime import timedelta
from functools import partial

from hoardstuff import jobs
from hoardstuff.bundles import learning
from hoardstuff.inventory.models import Collection
from hoardstuff.lookup import http
from hoardstuff.lookup.doubt import loads

from . import running
from .asking import NotAsked, need
from .here import Told, _alike

MOST_ASKED = 200  # questions in one run
KEPT = 60  # seconds that an answer waits in memory, since what matters of it is learned
LONGEST = 5 * 60  # seconds of one run, since other jobs wait for it


class Enough(Exception):  # noqa: N818 - nothing is wrong
    """This run has asked or taken as much as it may. HoardStuff ends it there, and the next one goes on."""


class Work:
    """One run of a job."""

    def __init__(self, installed: running.Installed):
        self._installed, self._asks = installed, installed.spec.get("permissions", {})
        self._left, self._until = MOST_ASKED, time.monotonic() + LONGEST

    def alike(self, how: Callable[[Told], Hashable], kinds: Iterable[str] = ()) -> dict[Hashable, int]:
        """How many things there are in all the collections of everyone that the plugin is for, by what *how* makes of
        each, the most first. See Here.alike(), but it is only told what `reads` in the plugin.json names: the rest is
        empty. With *kinds*, such as "books", only in collections of those."""
        need(self._asks, "things")
        found, kinds, reads = Counter(), {*kinds}, tuple(self._installed.spec["reads"])
        for shelf in Collection.objects.select_related("type"):
            if self._installed.key in shelf.type.plugins and (not kinds or shelf.type.lookup in kinds):
                for key, some in _alike(shelf.pk, how, reads).items():
                    found[key] += len(some)
        return dict(found.most_common())

    def due(self, kind: str, names: Iterable[str]) -> list[str]:
        """Those of these names to ask about now: what isn't known yet first, and then what may have changed."""
        return learning.due(self._installed.learns[kind], names)

    def learn(self, kind: str, name: str, data: dict) -> None:
        """Keeps what was found out about a name, for as many days as the plugin.json says. {} when there was nothing,
        so that it isn't asked again each time."""
        learning.learn(self._installed.learns[kind], name, data, self._installed.spec["learns"][kind]["days"])
        if time.monotonic() > self._until:  # once it is kept, so that nothing is asked for nothing
            raise Enough

    def ask(self, url: str, params: dict | None = None, *, pace: int = 1):
        """What a website answers in JSON, or None when it has nothing there. There are at least *pace* seconds between
        two questions. Raises SourceError when it can't answer: one name that it can't cope with shouldn't keep all
        others from their turn."""
        if not (websites := self._installed.spec.get("websites")):
            raise NotAsked("This needs “websites” in the plugin.json.")  # not shown
        if self._left <= 0 or time.monotonic() > self._until:
            raise Enough
        self._left -= 1
        name = url.removeprefix("https://").partition("/")[0]
        # Checked here too: limits.py finds who asks by looking back, and a plugin that is called by its base class or
        # from a sort may not be there to find.
        if not url.startswith("https://") or name not in websites:
            raise PermissionError(f"{self._installed.key} doesn't name {name} in its “websites”")
        body = http.fetch(name, url, params, pace=pace, keep=KEPT)
        try:
            return loads(body) if body else None
        except ValueError as exc:
            raise http.SourceError(f"{name} sent something that can't be read") from exc


def _run(installed: running.Installed, name: str) -> None:
    try:
        getattr(installed.feature, name)(Work(installed))
    except Enough:
        pass


def _jobs() -> dict[str, tuple[timedelta, Callable]]:
    return {
        f"{key}:{name}": (timedelta(hours=hours), partial(_run, installed, name))
        for key, installed in running.loaded().items()
        for name, hours in installed.spec.get("jobs", {}).items()
    }


jobs.MORE.append(_jobs)


def last_run(key: str) -> dict | None:
    """When a plugin last worked by itself, and whether that went well."""
    from hoardstuff.jobs.models import Job

    rows = Job.objects.filter(name__startswith=f"{key}:").exclude(finished_at=None)
    return rows.order_by("-finished_at").values("finished_at", "problem").first()
