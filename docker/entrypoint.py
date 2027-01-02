"""Starts HoardStuff in its container: takes the data folder, waits for the database, brings it up
to date and serves. With arguments it runs that manage.py command instead, as the same user."""

import fcntl
import os
import sqlite3
import sys
import time
import traceback
from contextlib import closing
from pathlib import Path

DATA = Path(os.environ["HOARDSTUFF_DATA_DIR"])
HELP = "https://raetha.github.io/hoardstuff/guide/upkeep.html#check-the-database"


def fail(message: str) -> None:
    sys.exit(f"HoardStuff can't start: {message}")


def hand_over(folder: Path, uid: int, gid: int) -> None:
    if folder.stat().st_uid != uid or folder.stat().st_gid != gid:
        for path in [folder, *folder.rglob("*")]:
            os.chown(path, uid, gid, follow_symlinks=False)


def step_down() -> None:
    """Gives up root for PUID and PGID, so files in the data folder belong to someone on the host.
    A container already started as another user (`user:` in Compose) stays that user."""
    if os.getuid() != 0:
        return
    try:
        uid, gid = int(os.environ.get("PUID") or 1000), int(os.environ.get("PGID") or 1000)
    except ValueError:
        fail("PUID and PGID must be numbers.")
    DATA.mkdir(parents=True, exist_ok=True)
    hand_over(DATA, uid, gid)
    if (backups := Path(os.environ.get("HOARDSTUFF_BACKUPS_DIR") or DATA)).is_dir() and backups != DATA:
        try:
            hand_over(backups, uid, gid)
        except OSError:
            pass  # a network folder may have its own idea of who owns it, and still take what is written
    os.setgroups([])
    os.setgid(gid)
    os.setuid(uid)
    os.environ["HOME"] = "/tmp"


def wait_for_database() -> None:
    from django.db import OperationalError, connection

    from hoardstuff import env

    for attempt in range(30):
        try:
            connection.ensure_connection()
            return
        except OperationalError as error:
            if attempt == 0:
                print(f"Waiting for the database: {error}", flush=True)
            time.sleep(2)
    where = "HOARDSTUFF_DATABASE_URL" if env.get("DATABASE_URL") else f"its address in {DATA / env.CHOSEN_DATABASE}"
    fail(f"the database didn't answer for a minute. Check {where}.")


def bring_up_to_date() -> None:
    """Updates the database for this version. Whoever runs the server reads here what is still wrong with it."""
    from django.db import DatabaseError
    from django.db.migrations.exceptions import InconsistentMigrationHistory

    from hoardstuff.siteconfig import structure

    try:
        left = structure.bring_up_to_date()
    except structure.Halfway as error:
        fail(f"{error} Your data is still there. More is on {HELP}")
    except (DatabaseError, InconsistentMigrationHistory) as error:
        traceback.print_exc()
        unknown = structure.unknown_steps()
        why = f" It was last used by another build, with steps that this one doesn't have: {', '.join(unknown)}."
        fail(
            f"the database can't be brought up to date: {str(error).rstrip('.')}.{why if unknown else ''} "
            "Your data is still there. What to do is on "
            f"{HELP}"
        )
    for one in left:
        print(f"In the database: {one.what}", flush=True)
    if left:
        print("HoardStuff left that as it is. Server settings, Database says more.", flush=True)


def left_behind() -> bool:
    """Whether there are accounts in a SQLite database that isn't used."""
    path = DATA / "hoardstuff.db"
    if not path.exists():
        return False
    try:
        with closing(sqlite3.connect(path)) as old:
            return old.execute("SELECT count(*) FROM accounts_user").fetchone()[0] > 0
    except sqlite3.Error:
        return False


def put_back() -> None:
    """Does what someone asked for on the Backups page: puts a backup in the place of everything here. HoardStuff
    stopped serving for it, and starts over afterwards, since everything it has read may be another now."""
    from hoardstuff.backups import RESTORE_STATE, Failed, closed, restoring, state

    wanted = state(RESTORE_STATE).get("step") == "go"
    for _ in range(20):  # what served until now may need a moment to let go
        try:
            with restoring.stopped():
                if not wanted:
                    restoring.leave()
                    return
                wait_for_database()
                with closed.sign():
                    try:
                        restoring.put_in(lambda line: print(line, flush=True))
                        print("The backup is put back", flush=True)
                    except Failed as error:
                        print(f"The backup wasn't put back. {error}", flush=True)
                    except restoring.Stuck as error:
                        fail(str(error))
            os.execvp("python3", ["python3", __file__])
        except Failed:
            if not wanted:
                return  # something else uses the data folder, and what is there may be its
            time.sleep(1)
        except OSError as error:
            if not wanted:
                return
            fail(f"a backup can't be put back: {error}")
    fail("a backup has to be put back, but another HoardStuff uses the same data folder. Stop that one first.")


def hold() -> None:
    """Says that HoardStuff runs, for as long as it does, so that nobody puts a backup back under its feet.
    Gunicorn takes the open file over."""
    try:
        lock = os.open(DATA / ".running", os.O_RDWR | os.O_CREAT, 0o600)
        os.set_inheritable(lock, True)
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        fail("a backup is being put back. Start it again when that is done.")
    except OSError:
        pass  # not every disk has locks


def main() -> None:
    step_down()
    if not os.access(DATA, os.W_OK):
        fail(f"user {os.getuid()} can't write to {DATA}. Check who owns that folder on the host, or set PUID and PGID.")
    if len(sys.argv) > 1:
        os.execvp("python3", ["python3", "/app/manage.py", *sys.argv[1:]])

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hoardstuff.settings")
    import django

    from hoardstuff import BUILD, env, https

    try:
        django.setup()
        workers, threads = env.number("WORKERS", 1), env.number("THREADS", 16)
    except env.ConfigError as error:
        fail(str(error))
    print(f"HoardStuff {BUILD} starting", flush=True)
    put_back()
    hold()
    wait_for_database()
    bring_up_to_date()
    from hoardstuff.market import beginning

    beginning.settle()
    if env.database_address(DATA) and left_behind():
        from hoardstuff.accounts.models import User

        if not User.objects.exists():
            print(
                "This database is empty, but there is one with SQLite in the data folder. To bring everything along, "
                "stop HoardStuff and run: docker compose run --rm hoardstuff copy_database", flush=True,
            )  # fmt: skip
    if workers > 1 and not env.get("REDIS_URL"):
        print(
            "HOARDSTUFF_WORKERS is above 1 without HOARDSTUFF_REDIS_URL, so each worker counts wrong passwords and "
            "paces outside lookups by itself. More guesses at a password get through, and lookups may go too fast. "
            "Use one worker, or add Valkey.", flush=True,
        )  # fmt: skip
    os.environ["HOARDSTUFF_ENTRYPOINT"] = os.path.abspath(__file__)
    os.execvp(
        "gunicorn",
        ["gunicorn", "hoardstuff.wsgi", "--config", "python:hoardstuff.serving",
         "--bind", "0.0.0.0:8000", "--workers", str(workers), "--threads", str(threads),
         "--worker-tmp-dir", "/dev/shm", "--timeout", "90", "--keep-alive", "5", "--no-control-socket",
         # https on its own port. FrontDoorMiddleware decides which proxies to believe, so gunicorn believes none.
         # Its shortcut for sending files writes past the encryption.
         "--bind", f"0.0.0.0:{https.PORT}", "--worker-class", "hoardstuff.worker.Worker",
         "--forwarded-allow-ips", "", "--no-sendfile"],
    )  # fmt: skip


if __name__ == "__main__":
    main()
