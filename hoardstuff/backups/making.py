"""Making a backup."""

import json
import logging
import os
import re
import shutil
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from django.utils.translation import gettext as _
from psycopg import IsolationLevel

from hoardstuff import BUILD, env, kept
from hoardstuff.packages import installed

from . import (
    ABOUT,
    BEFORE_ANOTHER,
    DATABASE,
    RESTORE_STATE,
    STATE,
    Backup,
    Failed,
    alone,
    every,
    folder,
    name_for,
    note,
    read,
    schedule,
    sealing,
)

log = logging.getLogger(__name__)

PART = ".making"
SET_ASIDE = "before-restore-"
RESTORING = ".restoring"  # what the names of everything that putting one back needs start with
RUNNING = ".running"
# What else is at the top of the data folder and never in a backup. Not the keys either: whoever gets hold of a backup
# could make links and seals with them, and a server is as well off with its own.
LEFT_OUT = {
    ABOUT,
    sealing.LIST,
    sealing.KEY,
    "secret_key",
    DATABASE,
    f"{DATABASE}-wal",
    f"{DATABASE}-shm",
    f"{DATABASE}-journal",
    STATE,
    RESTORE_STATE,
    RUNNING,
    kept.FILE,
    "fetched",  # what plugins need: anyone can download it
    "card-pictures",  # the same, from before the camera for cards was a plugin
    "lost+found",
    env.CHOSEN_DATABASE,
    "models",  # downloaded again when it is needed: see seeing/fetching.py
}
PLAIN_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*(\.[a-z0-9]+)?")
SPARE = 200 * 1024 * 1024  # what a backup leaves free: a full disk would stop HoardStuff itself


def in_the_backup(name: str) -> bool:
    """Whether something at the top of the data folder belongs in a backup. The database goes its own way.

    Plugins are code that runs here, so where those are is never filled from a backup."""
    path = settings.DATA_DIR / name
    mine = name in LEFT_OUT or name.startswith((SET_ASIDE, RESTORING))
    holds = any(other.resolve().is_relative_to(path.resolve()) for other in (folder(), settings.PLUGINS_DIR))
    return not mine and not path.is_symlink() and not holds


def comes_back(name: str) -> bool:
    """Whether something at the top of a backup's folder is put back. Its own name has to be plain: some disks take
    Restore.json or restore.json. for restore.json, and would let a backup write what it may not."""
    return bool(PLAIN_NAME.fullmatch(name)) and in_the_backup(name)


def _refuse(error: OSError) -> None:
    if not isinstance(error, FileNotFoundError):  # else it was deleted meanwhile
        raise error


def _files() -> Iterator[Path]:
    """Everything in the data folder but the database, whatever it is, so that nothing new is forgotten."""
    root = settings.DATA_DIR
    for place, folders, names in root.walk(on_error=_refuse):
        if place == root:
            folders[:] = filter(in_the_backup, folders)
            names = filter(in_the_backup, names)
        folders[:] = [name for name in folders if name != "__pycache__"]  # what Python made of plugins
        if place == Path(settings.MEDIA_ROOT):  # what waits to be brought in is gone within a day
            folders[:] = [name for name in folders if name != "imports"]
        yield from (path.relative_to(root) for name in names if not (path := place / name).is_symlink())


def has_files() -> bool:
    """Whether people put anything in the data folder, apart from its database."""
    media = Path(settings.MEDIA_ROOT).relative_to(settings.DATA_DIR)
    return any(path.is_relative_to(media) for path in _files())


def _same(one: Path, other: Path) -> bool:
    a, b = one.stat(), other.stat()
    return (a.st_size, a.st_mtime_ns) == (b.st_size, b.st_mtime_ns)


def need(room: int, where: Path) -> None:
    """Failed when a disk hasn't room for so many bytes more."""
    if shutil.disk_usage(where).free < room + SPARE:
        raise Failed(_("There isn't enough room on the disk."))


def put(source: Path, target: Path, *others: Path) -> None:
    """A copy of a file that takes no room where one of the others is the same and on the same disk."""
    target.parent.mkdir(parents=True, exist_ok=True)
    for other in others:
        try:
            if _same(source, other):
                os.link(other, target)
                return
        except OSError:
            pass  # there is none, or this disk has no links
    need(source.stat().st_size, target.parent)
    shutil.copyfile(source, target)
    times = source.stat()
    try:
        os.utime(target, ns=(times.st_atime_ns, times.st_mtime_ns))
        target.chmod(0o600)
    except OSError:
        pass  # a network folder may not allow it


def _copy_files(into: Path, before: Backup | None) -> None:
    for name in _files():
        if (into / name).exists():
            continue
        source = settings.DATA_DIR / name
        others = [before.path / name] if before else []
        if source.is_relative_to(settings.MEDIA_ROOT):  # these are written once and never changed
            others.append(source)
        try:
            put(source, into / name, *others)
        except FileNotFoundError:
            pass  # deleted meanwhile


def _copy_database(into: Path) -> None:
    if connection.vendor == "sqlite":
        connection.ensure_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT page_count * page_size FROM pragma_page_count(), pragma_page_size()")  # not shown
            need(cursor.fetchone()[0], into)
        with closing(sqlite3.connect(into / DATABASE)) as copy:
            connection.connection.backup(copy)
    else:
        from hoardstuff.siteconfig import copying

        need(0, into)  # how large it gets, only shows on the way
        # Everything as it is at one moment, while people go on changing things.
        still = {"postgresql": IsolationLevel.REPEATABLE_READ, "mysql": "repeatable read"}[connection.vendor]
        now = connection.settings_dict
        now = {**now, "OPTIONS": {**now["OPTIONS"], "isolation_level": still}}
        with copying.known_as("still", now), copying.known_as("copy", env.database("", into)):
            call_command("migrate", database="copy", interactive=False, verbosity=0)
            copying.everything("still", "copy")
    with closing(sqlite3.connect(into / DATABASE)) as copy:
        copy.execute("PRAGMA journal_mode=DELETE")  # one file, that can be read where nothing may be written
    (into / DATABASE).chmod(0o600)


def check(database: Path) -> None:
    try:
        with closing(sqlite3.connect(database)) as copy:
            if copy.execute("PRAGMA quick_check").fetchone()[0] == "ok":
                return
    except sqlite3.DatabaseError:
        pass
    raise Failed(_("The database is damaged."))


def count(database: Path, table: str) -> int:
    with closing(sqlite3.connect(database)) as copy:
        return copy.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def _make(why: str) -> Backup:
    while (folder() / name_for(now := timezone.now())).exists():  # there is one of this very second
        time.sleep(0.1)
    earlier = every()
    part = folder() / PART
    shutil.rmtree(part, ignore_errors=True)  # of one that was cut off
    part.mkdir(mode=0o700)
    try:
        # Files first and again after the database, so that every file it names is there.
        before = earlier[0] if earlier else None
        _copy_files(part, before)
        _copy_database(part)
        _copy_files(part, before)
        check(part / DATABASE)
        about = {
            "made": now.isoformat(),
            "why": why,
            "version": BUILD,
            "things": count(part / DATABASE, "inventory_item"),
            "people": count(part / DATABASE, "accounts_user"),
            # Said apart, so that whoever puts it back is asked about them (carried.py).
            "unsigned": sorted(path.name for path in (part / installed.UNSIGNED).glob("*")),
            "size": sum(path.stat().st_size for path in part.rglob("*") if path.is_file()),
        }
        about = sealing.sealed(about, sealing.write_list(part, before))
        with (part / ABOUT).open("w") as out:
            json.dump(about, out, indent=2)
        for name in (DATABASE, sealing.LIST, ABOUT):  # on the disk before it counts as a backup
            with (part / name).open("rb") as file:
                os.fsync(file.fileno())
        done = part.rename(folder() / name_for(now))
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    if why != BEFORE_ANOTHER:  # the oldest may be the one that is put back
        for old in every()[schedule.kept() :]:
            shutil.rmtree(old.path, ignore_errors=True)
    return read(done)


def make(why: str) -> Backup | None:
    """Makes a backup and forgets the oldest, or says why it can't. None when one is being made already."""
    try:
        folder().mkdir(mode=0o700, parents=True, exist_ok=True)
        with alone() as free:
            if not free:
                return None
            note(tried=time.time(), error="")
            made = _make(why)
            note(asked=0)
            return made
    except Exception as error:  # from the disk or the database: all are shown the same way
        if isinstance(error, OSError):
            reason = f"{error.strerror or error}: {error.filename}" if error.filename else str(error)
        else:
            reason = (
                _("The database couldn't be read: %(error)s") % {"error": error}
                if isinstance(error, DatabaseError)
                else str(error)
            )
        try:
            note(asked=0, error=reason)
        except OSError:
            pass  # the log has it
        raise Failed(reason) from error


def before_an_update(*, repairs: bool = False) -> None:
    """Called before the database is changed. Only for SQLite: this version can't read another database as it was."""
    if connection.vendor != "sqlite":
        return
    executor = MigrationExecutor(connection)
    old = executor.loader.applied_migrations
    if not old or not repairs and not executor.migration_plan(executor.loader.graph.leaf_nodes()):
        return
    try:
        if schedule.days():
            print("Making a backup before the update", flush=True)  # not shown
            make("before an update")
    except (Failed, DatabaseError) as error:
        log.warning("There is no backup from before this update: %s", error)


def beside_the_data() -> bool:
    """Whether one broken disk would take the backups along with the data."""
    try:
        return folder().stat().st_dev == settings.DATA_DIR.stat().st_dev
    except OSError:
        return folder().is_relative_to(settings.DATA_DIR)
