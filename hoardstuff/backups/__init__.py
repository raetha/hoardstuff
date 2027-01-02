"""Backups: which there are, and what is in one.

Each is a folder that looks like the data folder of a server with SQLite, whichever database it came from, with a
backup.json that says what it is. Files that didn't change are hard links to those in the backup before, so a
backup takes little more room than its database."""

import fcntl
import io
import json
import re
import time
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext_lazy

DATABASE = "hoardstuff.db"
ABOUT = "backup.json"
NAME = re.compile(r"hoardstuff-\d{4}-\d\d-\d\d-\d{6}")
CHUNK = 256 * 1024


BEFORE_ANOTHER = "before putting another back"

# Why a backup was made, as its own file says it, and as people read it. A new reason goes in here too.
REASONS = {
    "by the schedule": gettext_lazy("Made by the schedule."),
    "when asked": gettext_lazy("Made when asked."),
    "before an update": gettext_lazy("Made before an update."),
    BEFORE_ANOTHER: gettext_lazy("Made before putting another back."),
}


class Failed(Exception):
    """Why there is no backup, or why one can't be put back. The message is shown to the person."""


def folder() -> Path:
    return settings.BACKUPS_DIR


@dataclass(frozen=True)
class Backup:
    path: Path
    made: datetime
    why: str
    version: str
    things: int
    people: int
    size: int
    knows_code: bool = False  # whether it says which plugins without a signature there were: older ones don't

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def reason(self) -> str:
        return REASONS.get(self.why, "")


def read(path: Path) -> Backup | None:
    """What a folder says about itself, or None if it isn't a whole backup."""
    try:
        about = json.loads((path / ABOUT).read_text())
        made = datetime.fromisoformat(about["made"])
        if made.tzinfo is None:
            return None
        said = [str(about[key])[:60] for key in ("why", "version")]
        counts = [int(about[key]) for key in ("things", "people", "size")]
        return Backup(path, made, *said, *counts, isinstance(about.get("unsigned"), list))
    except OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError:
        return None


def every() -> list[Backup]:
    """The newest first."""
    try:
        found = [read(path) for path in folder().iterdir() if NAME.fullmatch(path.name)]
    except OSError:
        return []
    return sorted(filter(None, found), key=lambda backup: backup.made, reverse=True)


@contextmanager
def alone(tries: int = 5):
    """Whether this process may make a backup: only one at a time does. Tries for a second, since a page that asks
    whether one is busy holds the lock for a moment too."""
    with open(folder() / ".lock", "w") as lock:
        for left in reversed(range(tries)):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if left:
                    time.sleep(0.2)
            else:
                yield True
                return
        yield False


def busy() -> bool:
    if not (folder() / ".lock").exists():
        return False
    try:
        with alone(tries=1) as free:
            return not free
    except OSError:
        return False


# ---- how the last try went. Not in the database, which may be what is wrong.


STATE = "backups.json"


RESTORE_STATE = "restore.json"  # what is being put back, which restoring.py keeps


def state(name: str = STATE) -> dict:
    """asked (when someone wanted one), tried (when the last one started), and error (why it failed)."""
    try:
        return json.loads((settings.DATA_DIR / name).read_text())
    except OSError, ValueError:
        return {}


def note(name: str = STATE, **changes) -> None:
    from hoardstuff.https.certificate import write

    write(settings.DATA_DIR / name, json.dumps({**state(name), **changes}).encode())


# ---- downloading one


class _Pipe(io.RawIOBase):
    """Holds what is written until it is taken away."""

    def __init__(self):
        self.waiting = bytearray()

    def writable(self):
        return True

    def write(self, some):
        self.waiting += some
        return len(some)

    def take(self) -> bytes:
        some, self.waiting = bytes(self.waiting), bytearray()
        return some


def zipped(backup: Backup) -> Iterator[bytes]:
    """The backup as one file, made while it is sent: there may be no room for it anywhere."""
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w", strict_timestamps=False) as out:
        for path in sorted(path for path in backup.path.rglob("*") if path.is_file()):
            about = zipfile.ZipInfo.from_file(path, Path(backup.name) / path.relative_to(backup.path))
            # Pictures don't get any smaller.
            about.compress_type = zipfile.ZIP_DEFLATED if path.name == DATABASE else zipfile.ZIP_STORED
            with path.open("rb") as source, out.open(about, "w") as target:
                while some := source.read(CHUNK):
                    target.write(some)
                    if pipe.waiting:
                        yield pipe.take()
    yield pipe.take()


def name_for(moment: datetime) -> str:
    return f"hoardstuff-{timezone.localtime(moment):%Y-%m-%d-%H%M%S}"
