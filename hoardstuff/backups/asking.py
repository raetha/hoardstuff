"""Putting a backup back from the browser: what someone asked for, and how far it is.

The steps are locked (its password is wanted), opening (it is made ready, in a process of its own), ready (someone
has to say yes), go (HoardStuff stops serving and does it), and then done or failed. They are in the file that
restoring.py keeps, and not in the database, which is replaced on the way."""

import fcntl
import json
import logging
import os
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.utils.translation import gettext as _

from hoardstuff.accounts.models import User
from hoardstuff.jobs import every as each

from . import RESTORE_STATE, Failed, carried, folder, locking, making, note, read, restoring, state

log = logging.getLogger(__name__)

STARTING = 60  # seconds it may take to get going
WAITS = 24 * 60 * 60  # seconds that one waits for a yes. It takes room, and holds everyone's data.
MOST_SENT = 64 * 1024 * 1024 * 1024
OPEN = f"{restoring.WORK}-opening"


def possible() -> bool:
    """Whether HoardStuff can stop and start by itself. Not when it was started without its container."""
    return "gunicorn.arbiter" in sys.modules and bool(os.environ.get("HOARDSTUFF_ENTRYPOINT"))


@contextmanager
def _only_one(tries: int = 1):
    """Tries for a while if asked to, since a page that looks how far it is holds the lock for a moment too."""
    with open(restoring.here(OPEN), "w") as lock:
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


def now() -> dict:
    """How far it is. One that was cut off while it was made ready has failed."""
    found = state(RESTORE_STATE)
    if found.get("step") == "opening" and not 0 <= time.time() - found.get("asked", 0) < STARTING:
        with _only_one() as free:
            if free:
                found = state(RESTORE_STATE)  # it may be done since
                if found.get("step") == "opening":
                    return _failed(_("Something stopped it before it was done. The container's log may say what."))
    for key in ("made", "before_made"):
        if found.get(key):
            found[key] = datetime.fromisoformat(found[key])
    return found


def _failed(why: str) -> dict:
    note(RESTORE_STATE, step="failed", error=why)
    return state(RESTORE_STATE)


def busy() -> bool:
    return now().get("step") in ("opening", "go")


def _start_over(**what) -> None:
    from hoardstuff.https.certificate import write

    write(restoring.here(RESTORE_STATE), json.dumps({"asked": time.time(), **what}).encode())


def files() -> list[str]:
    """Backups that someone put in the backup folder as one file. The way in for one that is too big to send."""
    ends = (".zip", f".zip{locking.ENDING}")
    try:
        return sorted(
            path.name for path in folder().iterdir()
            if path.name.endswith(ends) and path.is_file() and not path.is_symlink()
        )  # fmt: skip
    except OSError:
        return []


def _who(by: str) -> str:
    return repr(by) if by else "Someone with the setup code"  # not shown


def take(sent, by: str) -> None:
    """Keeps a file that someone sent, and starts on it."""
    restoring.clear()
    target = restoring.here(restoring.SENT)
    os.replace(sent.temporary_file_path(), target)
    choose(target, by)


def choose(source: Path, by: str) -> None:
    """Makes a backup ready, or waits for its password first."""
    log.warning("%s wants to put a backup back: %s", _who(by), source.name)
    if restoring.is_locked(source):
        _start_over(step="locked", source=str(source), by=by)
    else:
        _open(source, by)


def unlock(password: str) -> None:
    """Goes on with one that is locked. Failed when that isn't its password."""
    found = state(RESTORE_STATE)
    source = Path(found["source"])
    with source.open("rb") as file:
        locking.key_of(file, password)
    _open(source, found["by"], password)


def _open(source: Path, by: str, password: str = "") -> None:
    """In a process of its own, for the same reasons as making one (schedule.start). The password goes in where no
    list of processes shows it."""
    _start_over(step="opening", by=by)
    command = [sys.executable, str(settings.BASE_DIR / "manage.py"), "prepare_restore"]
    asked = json.dumps({"source": str(source), "password": password}).encode()

    def work():
        code = subprocess.run(command, input=asked, check=False).returncode
        if code and state(RESTORE_STATE).get("step") == "opening":
            _failed(_("Something stopped it before it was done. The container's log may say what."))

    threading.Thread(target=work, name="restore", daemon=True).start()


def prepare(source: Path, password: str) -> None:
    """What that process does."""
    with _only_one(tries=5) as free:
        if not free:
            return
        try:
            found = restoring.prepare(source, password)
        except Failed as error:
            _failed(str(error))
        except Exception:
            _failed(_("Something went wrong. The container's log may say what."))
            raise
        else:
            # The key is of what was shown, so that a yes is never for another one.
            note(RESTORE_STATE, step="ready", key=secrets.token_hex(8), **found)


def go(key: str, by: str, code_too: bool = False) -> bool:
    """Has HoardStuff stop serving and put it back, with *code_too* also the plugins in it that aren't signed. False
    when it isn't what is ready."""
    found = state(RESTORE_STATE)
    if found.get("step") != "ready" or not secrets.compare_digest(found["key"].encode(), key.encode()):
        return False
    log.warning("%s puts back the backup of %s, which replaces everything here", _who(by), found["made"])
    note(RESTORE_STATE, by=by, went=time.time())
    # Files without any account are from a server whose database is gone or elsewhere. A backup of them couldn't be
    # put back, so they stay as they are, in a folder of their own.
    lost = not User.objects.exists() and making.has_files()
    restoring.begin(**({"aside": restoring.dated()} if lost else {}), code=carried.of(found, code_too))
    # Gunicorn finishes what is busy, stops, and starts docker/entrypoint.py again (hoardstuff/serving.py).
    os.kill(os.getppid(), signal.SIGTERM)
    return True


def stop() -> None:
    """Forgets one that nobody said yes to, or what came of the last one."""
    if state(RESTORE_STATE).get("step") != "go":
        restoring.tidy()
        restoring.here(RESTORE_STATE).unlink(missing_ok=True)


def before() -> datetime | None:
    """When the backup was made that has what was here before."""
    name = state(RESTORE_STATE).get("before")
    found = read(folder() / name) if name else None
    return found.made if found else None


def aside() -> str:
    """The folder with what was here before, if it was kept as it was."""
    name = state(RESTORE_STATE).get("aside", "")
    return name if name.startswith(making.SET_ASIDE) and restoring.here(name).is_dir() else ""


@each(minutes=60)
def forget() -> None:
    found = state(RESTORE_STATE)
    if found.get("step") in ("locked", "ready") and time.time() - found.get("asked", 0) > WAITS:
        stop()


def room() -> int:
    """How large a file there is room for: it is unpacked beside itself."""
    return min(MOST_SENT, max(shutil.disk_usage(settings.DATA_DIR).free // 2, 0))
