"""Putting a backup back, while HoardStuff is stopped."""

import fcntl
import os
import shutil
import sqlite3
import zipfile
from collections.abc import Callable
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from hoardstuff import env
from hoardstuff.accounts.models import User
from hoardstuff.siteconfig import copying

from . import ABOUT, DATABASE, Backup, Failed, folder, making, read

WORK = ".restoring"
UNPACKED = ".unpacked"


@contextmanager
def _stopped():
    """HoardStuff holds this lock while it serves (docker/entrypoint.py)."""
    with open(settings.DATA_DIR / making.RUNNING, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failed("HoardStuff is running. Stop it first: docker compose stop hoardstuff") from None
        yield


def _unpacked(path: Path) -> Path:
    into = folder() / UNPACKED
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir(mode=0o700)
    try:
        with zipfile.ZipFile(path) as packed:
            packed.extractall(into)
    except (zipfile.BadZipFile, OSError) as error:
        raise Failed(f"{path.name} can't be unpacked: {error}") from error
    return next((about.parent for about in (into / ABOUT, *into.glob(f"*/{ABOUT}")) if about.exists()), into)


def _find(name: str) -> Backup:
    path = folder() / name  # a whole path stays what it is
    if not path.exists() and path.with_name(f"{path.name}.zip").exists():
        path = path.with_name(f"{path.name}.zip")
    if not path.exists():
        raise Failed(f"There is no {name} in {folder()}.")
    if path.is_file():
        path = _unpacked(path)
    found = read(path)
    if found is None:
        raise Failed(f"{name} isn't a whole HoardStuff backup.")
    return found


def _refuse_newer(database: Path) -> None:
    """A database can be brought up to date, but not back."""
    with closing(sqlite3.connect(database)) as copy:
        applied = copy.execute("SELECT app, max(name) FROM django_migrations GROUP BY app").fetchall()
    known = {}
    for app, name in MigrationExecutor(None).loader.disk_migrations:
        known[app] = max(name, known.get(app, ""))
    if any(name > known.get(app, "") for app, name in applied):
        raise Failed("This backup is from a newer version of HoardStuff. Update first.")


def _prepare(backup: Backup) -> Path:
    """Everything from the backup, ready beside the data, with its database brought up to date."""
    work = settings.DATA_DIR / WORK
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(mode=0o700)
    for source in backup.path.rglob("*"):
        name = source.relative_to(backup.path)
        if source.is_file() and name.parts != (ABOUT,):
            once = source.is_relative_to(backup.path / "media")
            making.put(source, work / name, *([source] if once else []))
    making.check(work / DATABASE)
    _refuse_newer(work / DATABASE)
    with copying.known_as("backup", env.database("", work)):
        call_command("migrate", database="backup", interactive=False, verbosity=0)
    return work


def _swap(work: Path) -> Path:
    """Moves what is here aside and the backup in, or leaves everything as it was."""
    aside = settings.DATA_DIR / f"{making.SET_ASIDE}{datetime.now():%Y-%m-%d-%H%M%S}"
    aside.mkdir(mode=0o700)
    database = [f"{DATABASE}{end}" for end in ("", "-wal", "-shm", "-journal")]
    here = [path for path in settings.DATA_DIR.iterdir() if path.name in database or making.in_the_backup(path.name)]
    moves = [(path, aside / path.name) for path in here]
    moves += [(path, settings.DATA_DIR / path.name) for path in work.iterdir()]
    done = []
    try:
        for source, target in moves:
            os.rename(source, target)
            done.append((source, target))
    except OSError as error:
        for source, target in reversed(done):
            os.rename(target, source)
        aside.rmdir()
        raise Failed(f"{error.filename} can't be moved: {error.strerror}. Nothing was changed.") from error
    return aside


def restore(name: str, tell: Callable[[str], None] = lambda line: None, *, keep_present: bool = True) -> Path:
    """Puts a backup in the place of everything here. Gives the folder where the old files are."""
    folder().mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with _stopped():
            backup = _find(name)
            work = _prepare(backup)
            if connection.vendor != "sqlite":
                call_command("migrate", interactive=False, verbosity=0)
                if keep_present and User.objects.exists():
                    tell("Making a backup of what is here now")
                    if making.make("before putting another back") is None:
                        raise Failed("A backup is being made. Try again when it is done.")
                with copying.known_as("backup", env.database("", work)):
                    copying.everything("backup", "default", tell)
                for path in work.glob(f"{DATABASE}*"):
                    path.unlink()
            connection.close()
            return _swap(work)
    except copying.Failed as error:
        raise Failed(str(error)) from error
    except OSError as error:
        raise Failed(f"{error.strerror or error}: {error.filename}") from error
    finally:
        shutil.rmtree(settings.DATA_DIR / WORK, ignore_errors=True)
        shutil.rmtree(folder() / UNPACKED, ignore_errors=True)
