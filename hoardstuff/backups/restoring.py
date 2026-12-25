"""Putting a backup back.

First everything is made ready beside the data: unpacked, checked and brought up to date (prepare). That can be
done while HoardStuff serves pages. Then it trades places with what is here (put_in), which can't.

How far it is, is noted in a file in the data folder: a power cut can come at any moment, and the database is one
of the things that are replaced. So put_in can always be called again, and either finishes or takes everything back.
"""

import fcntl
import os
import shutil
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.utils.translation import gettext as _

from hoardstuff import env, kept
from hoardstuff.accounts.models import Device, User
from hoardstuff.siteconfig import copying, structure

from . import ABOUT, BEFORE_ANOTHER, DATABASE, RESTORE_STATE, Failed, folder, locking, making, note, read, state
from .unpacking import save, unpack

WORK = making.RESTORING
SENT = f"{making.RESTORING}-sent"  # a file from someone's computer
UNLOCKED = f"{making.RESTORING}-unlocked"
ASIDE = f"{making.RESTORING}-aside"
ALIAS = "backup"
MOST_TRIES = 3
PATIENCE = 10 * 60  # seconds to wait for a backup that is being made


class Stuck(Exception):
    """What was here couldn't be moved back either. The message says where it is."""


def here(name: str) -> Path:
    return settings.DATA_DIR / name


@contextmanager
def stopped():
    """HoardStuff holds this lock while it serves (docker/entrypoint.py)."""
    with open(here(making.RUNNING), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failed(_("HoardStuff is running. Stop it first: docker compose stop hoardstuff")) from None
        yield


# ---- making it ready


def _refuse_newer(database: Path) -> None:
    """A database can be brought up to date, but not back."""
    with closing(sqlite3.connect(database)) as copy:
        applied = copy.execute("SELECT app, max(name) FROM django_migrations GROUP BY app").fetchall()
    known = {}
    for app, name in MigrationExecutor(None).loader.disk_migrations:
        known[app] = max(name, known.get(app, ""))
    if any(name > known.get(app, "") for app, name in applied):
        raise Failed(_("This backup is from a newer version of HoardStuff. Update first."))


def _refuse_strange(database: Path) -> None:
    """HoardStuff has no triggers, views or virtual tables. They would do things that nobody asked for."""
    with closing(sqlite3.connect(database)) as copy:
        copy.execute("PRAGMA trusted_schema=OFF")
        strange = copy.execute(
            "SELECT count(*) FROM sqlite_master WHERE type NOT IN ('table', 'index') OR sql LIKE 'CREATE VIRTUAL%'"
        )
        if strange.fetchone()[0]:
            raise Failed(_("This isn't a whole HoardStuff backup."))


def _fetch(source: Path, work: Path, password: str) -> None:
    """Everything in the backup, in the folder where it is made ready."""
    if source.is_dir():
        for path in source.rglob("*"):
            name = path.relative_to(source)
            wanted = name.parts[0] in (DATABASE, ABOUT) or making.in_the_backup(name.parts[0])
            if wanted and path.is_file() and not path.is_symlink():
                making.put(path, work / name, *([path] if name.parts[0] == "media" else []))
        return
    with source.open("rb") as file:
        if not locking.is_locked(file):
            unpack(file, work)
            return
        unlocked = here(UNLOCKED)
        unlocked.unlink(missing_ok=True)
        save(locking.unlock(file, password), unlocked)
    if source == here(SENT):
        source.unlink()
    with unlocked.open("rb") as file:
        unpack(file, work)
    unlocked.unlink()


def _bring_up_to_date(database: Path) -> dict:
    """Updates the backup's own database, and tries what HoardStuff needs of it to start. Gives what is in it."""
    making.check(database)
    _refuse_strange(database)
    _refuse_newer(database)
    with copying.known_as(ALIAS, env.database("", database.parent)) as there:
        call_command("migrate", database=ALIAS, interactive=False, verbosity=0)
        structure.repair(there)
        for model in copying.all_models():
            model._base_manager.using(ALIAS).first()
        if connection.vendor != "sqlite":
            there.check_constraints()  # the other database would refuse it later
        # A browser that was signed out since would be let in again.
        Session.objects.using(ALIAS).all().delete()
        Device.objects.using(ALIAS).all().delete()
        people = User.objects.using(ALIAS).filter(is_active=True)
        admins = [str(person) for person in people.filter(is_staff=True).order_by("pk")[:10]]
        if not admins:
            raise Failed(_("Nobody in this backup can run the server."))
        with there.cursor() as cursor:
            cursor.execute("PRAGMA journal_mode=DELETE")  # one file again
    return {
        "admins": admins,
        "things": making.count(database, "inventory_item"),
        "people": making.count(database, "accounts_user"),
    }


def prepare(source: Path, password: str = "") -> dict:
    """Makes a backup ready beside the data: a folder, or a zip file that may be locked. Gives what is in it."""
    work = here(WORK)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(mode=0o700)
    try:
        _fetch(source, work, password)
        backup = read(work)
        if backup is None or not (work / DATABASE).is_file():
            raise Failed(_("This isn't a whole HoardStuff backup."))
        (work / ABOUT).unlink()
        try:
            found = _bring_up_to_date(work / DATABASE)
        except (DatabaseError, sqlite3.Error, ValueError, LookupError) as error:  # it can hold anything
            raise Failed(_("The database in this backup can't be used: %(error)s") % {"error": error}) from error
        return {"made": backup.made.isoformat(), "version": backup.version, **found}
    except OSError as error:
        clear()
        raise Failed(f"{error.strerror or error}: {error.filename}") from error
    except BaseException:
        clear()
        raise


def clear() -> None:
    """Takes away everything that was made ready. Not what is set aside, which may be all there is of it."""
    shutil.rmtree(here(WORK), ignore_errors=True)
    for name in (SENT, UNLOCKED):
        here(name).unlink(missing_ok=True)


# ---- trading places


def _database_files() -> list[str]:
    return [f"{DATABASE}{end}" for end in ("", "-wal", "-shm", "-journal")]


def _plan(aside: str) -> dict:
    """What goes and what comes, by name. Worked out once: later it can't be seen any more."""
    lite = connection.vendor == "sqlite"
    if not (here(WORK) / DATABASE).is_file():
        raise Failed(_("The backup that was made ready is gone."))
    goes = [path.name for path in settings.DATA_DIR.iterdir() if making.in_the_backup(path.name)]
    goes += [name for name in _database_files() if lite and here(name).exists()]
    comes = [path.name for path in here(WORK).iterdir() if lite or path.name not in _database_files()]
    return {"aside": aside, "goes": goes, "comes": comes}


def _swap(plan: dict) -> None:
    aside, work = here(plan["aside"]), here(WORK)
    aside.mkdir(mode=0o700, exist_ok=True)
    for name in plan["goes"]:
        if not (aside / name).exists() and here(name).exists():
            os.rename(here(name), aside / name)
    for name in plan["comes"]:
        if (work / name).exists():
            os.rename(work / name, here(name))


def _swap_back(plan: dict) -> None:
    aside, work = here(plan["aside"]), here(WORK)
    for name in plan["comes"]:
        if not (work / name).exists() and here(name).exists():
            os.rename(here(name), work / name)
    for name in plan["goes"]:
        if (aside / name).exists():
            os.rename(aside / name, here(name))
    if aside.exists():
        aside.rmdir()


def _back_up_present(tell: Callable[[str], None]) -> str:
    tell("Making a backup of what is here now")
    until = time.monotonic() + PATIENCE
    while (made := making.make(BEFORE_ANOTHER)) is None:
        if time.monotonic() > until:
            raise Failed(_("A backup is being made. Try again when it is done."))
        time.sleep(1)
    return made.name


def _replace(tell: Callable[[str], None]) -> None:
    now, lite = state(RESTORE_STATE), connection.vendor == "sqlite"
    if now.get("tries", 0) >= MOST_TRIES:
        raise Failed(_("Something stopped it each time. The container's log may say what."))
    note(RESTORE_STATE, tries=now.get("tries", 0) + 1)
    if not now.get("plan"):
        if not lite:
            call_command("migrate", interactive=False, verbosity=0)
        before = _back_up_present(tell) if now.get("back_up") and User.objects.exists() else ""
        note(RESTORE_STATE, before=before, plan=_plan(now["aside"]))
    connection.close()
    _swap(state(RESTORE_STATE)["plan"])
    if not lite:
        with copying.known_as(ALIAS, env.database("", here(WORK))):
            call_command("migrate", database=ALIAS, interactive=False, verbosity=0)  # a newer version may go on with it
            copying.everything(ALIAS, "default", tell)
    note(RESTORE_STATE, step="done", error="")


def _why(error: Exception) -> str:
    if isinstance(error, OSError):
        return _("%(file)s can't be moved: %(error)s.") % {"file": error.filename, "error": error.strerror or error}
    return str(error).rstrip(".") + "."


def put_in(tell: Callable[[str], None] = lambda line: None) -> None:
    """Puts what was made ready in the place of everything here, or leaves all as it was and says why.

    Only while HoardStuff doesn't serve anything. Goes on with one that was cut off."""
    try:
        _replace(tell)
    except (Failed, copying.Failed, DatabaseError, OSError) as error:
        connection.close()
        plan = state(RESTORE_STATE).get("plan")
        try:
            if plan:
                _swap_back(plan)
        except OSError as worse:
            raise Stuck(
                f"a backup couldn't be put back ({_why(error)}), and what was here couldn't be moved back either "
                f"({_why(worse)}). Nothing is lost: it is in {here(plan['aside'])}."
            ) from worse
        reason = f"{_why(error)} {_('Nothing was changed.')}"
        clear()
        try:
            note(RESTORE_STATE, step="failed", error=reason, plan=None)
        except OSError:  # a full disk, say. It must not be tried for ever.
            here(RESTORE_STATE).unlink(missing_ok=True)
        raise Failed(reason) from error
    kept.changed()
    tidy()


def tidy() -> None:
    """Takes away what is left of one that is done, or that nobody went on with."""
    if state(RESTORE_STATE).get("step") == "done":  # else it may be all there is of what was here
        shutil.rmtree(here(ASIDE), ignore_errors=True)
    clear()


def leave() -> None:
    """When HoardStuff starts: forgets one that nobody said yes to. This version may not be the one that checked it."""
    tidy()
    for path in settings.DATA_DIR.glob(f"{SENT}-*"):  # an upload that was cut off
        path.unlink(missing_ok=True)
    if state(RESTORE_STATE).get("step") in ("locked", "ready"):
        here(RESTORE_STATE).unlink(missing_ok=True)
    elif state(RESTORE_STATE).get("step") == "opening":
        note(RESTORE_STATE, step="failed", error=_("HoardStuff was restarted before it was done."))


# ---- the command


def _find(name: str) -> Path:
    path = folder() / name  # a whole path stays what it is
    for one in (path, path.with_name(f"{path.name}.zip"), path.with_name(f"{path.name}.zip{locking.ENDING}")):
        if one.exists():
            return one
    raise Failed(f"There is no {name} in {folder()}.")


def is_locked(source: Path) -> bool:
    if source.is_dir():
        return False
    with source.open("rb") as file:
        return locking.is_locked(file)


def restore(
    name: str, tell: Callable[[str], None] = lambda line: None, *,
    keep_present: bool = True, ask: Callable[[], str] = str,
) -> Path:  # fmt: skip
    """Puts a backup in the place of everything here. Gives the folder where the old files are."""
    folder().mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        with stopped():
            if state(RESTORE_STATE).get("step") == "go":
                raise Failed("Another one is halfway. Start HoardStuff, which finishes it, and then stop it again.")
            source = _find(name)
            prepare(source, ask() if is_locked(source) else "")
            aside = f"{making.SET_ASIDE}{datetime.now():%Y-%m-%d-%H%M%S}"
            begin(aside=aside, back_up=keep_present and connection.vendor != "sqlite")
            put_in(tell)
            here(RESTORE_STATE).unlink(missing_ok=True)  # whoever typed the command knows how it went
            return here(aside)
    except OSError as error:
        raise Failed(f"{error.strerror or error}: {error.filename}") from error


def begin(*, aside: str = ASIDE, back_up: bool = True) -> None:
    """From here on it goes on until it is done, also after a restart."""
    note(RESTORE_STATE, step="go", aside=aside, back_up=back_up, tries=0, plan=None, before="", error="")
