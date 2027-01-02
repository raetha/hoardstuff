"""Answers that are kept in memory until something in the database changes.

    @kept.until_changed(most=100)
    def allowed(user): ...

Nothing has to say what an answer depends on, or remember to throw it away: every write to the database, from
anywhere, makes all that is kept old. Only the tables in QUIET don't count, since nobody keeps anything that comes
from them. Between two changes people mostly look around, and that is when the same questions come back.

An answer is shared by everyone who asks, in several threads: never change what comes out.

What tells the changes apart is a random word that each one replaces. It is in a file in the data folder, so that
other workers and commands count too, or in Valkey when that is used."""

import re
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.db.backends.signals import connection_created

QUIET = {
    "django_session", "accounts_device", "api_token", "api_answered", "api_grant", "jobs_job", "seeing_look",
    "bundles_learned",
}  # fmt: skip
# A UNION starts with a bracket, on databases other than SQLite.
READS = re.compile(r"[\s(]*(SELECT|PRAGMA|SAVEPOINT|RELEASE|ROLLBACK|BEGIN|COMMIT|SET|SHOW|EXPLAIN)\b", re.IGNORECASE)
TABLE = re.compile(r"\s*(?:INSERT(?: OR \w+| IGNORE)? INTO|UPDATE|DELETE FROM)\s+[\"`]?(\w+)", re.IGNORECASE)
FILE = ".changes"
LONGEST = 30 * 60  # seconds, so that what nobody asks for again doesn't stay in memory

_all: list[Kept] = []


# ---- noticing changes


def _word() -> str:
    """What stands for the database as it is now, or nothing when that can't be told."""
    if settings.SHARED_CACHE:
        return cache.get(FILE) or changed()
    try:
        return (settings.DATA_DIR / FILE).read_text()
    except FileNotFoundError:
        return changed()
    except OSError:
        return ""


def changed() -> str:
    """Makes everything that is kept old."""
    word = secrets.token_hex(8)
    if settings.SHARED_CACHE:
        cache.set(FILE, word, None)
        return word
    try:
        (settings.DATA_DIR / FILE).write_text(word)
    except OSError:
        for one in _all:
            one.off = True  # nobody would notice the next change either
        return ""
    return word


def _after_commit(work: Callable) -> None:
    connection.on_commit(work)


def _watch(execute, sql, params, many, context):
    found = execute(sql, params, many, context)
    if not READS.match(sql):
        table = TABLE.match(sql)
        if not table or table[1] not in QUIET:
            _after_commit(changed)
    return found


def watch(connection, **_) -> None:
    if connection.alias == "default" and _watch not in connection.execute_wrappers:
        connection.execute_wrappers.append(_watch)


connection_created.connect(watch)


# ---- keeping


def _halfway() -> bool:
    """Whether this thread may see changes that nobody else sees yet, and that may never come."""
    return connection.in_atomic_block


class Kept:
    def __init__(self, work: Callable, most: int):
        self.work, self.most, self.off = work, most, False
        self._found: OrderedDict = OrderedDict()  # what was asked: (word, when, answer)
        self._one_at_a_time = threading.RLock()

    def __call__(self, *asked):
        if self.off or _halfway():
            return self.work(*asked)
        if (known := self._known(asked, _word())) is not None:
            return known[0]
        # Whoever comes in the meantime waits for this answer: working it out twice at once takes longer than twice.
        with self._one_at_a_time:
            word = _word()  # before the work, so that a change while it is going on makes it old
            if (known := self._known(asked, word)) is not None:
                return known[0]
            answer = self.work(*asked)
            if word:
                now = time.monotonic()
                old = [key for key, (its, when, _) in self._found.items() if its != word or now - when > LONGEST]
                for key in old:
                    del self._found[key]
                self._found[asked] = (word, now, answer)
                while len(self._found) > self.most:
                    self._found.popitem(last=False)
            return answer

    def _known(self, asked, word) -> tuple | None:
        found = self._found.get(asked)
        return (found[2],) if found and word and found[0] == word else None

    def clear(self) -> None:
        self._found.clear()


def until_changed(*, most: int) -> Callable:
    """Keeps the answers of a function to the *most* different questions."""

    def keep(work: Callable) -> Callable:
        one = Kept(work, most)
        _all.append(one)
        return wraps(work)(one)

    return keep


def clear() -> None:
    for one in _all:
        one.clear()
