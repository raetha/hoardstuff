"""Putting a backup back from the Backups page: what anyone may send, every step, and being cut off at any moment."""

import base64
import io
import json
import os
import signal
import sqlite3
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.sessions.models import Session
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from hoardstuff import backups, serving, siteconfig
from hoardstuff.accounts import access
from hoardstuff.accounts.models import User
from hoardstuff.backups import asking, closed, doubting, locking, making, restoring, sealing, unpacking
from hoardstuff.inventory.models import Collection, Item, Place
from hoardstuff.setup import databases
from tests.test_backups import _change_everything, _files, _present, _pretend, data  # noqa: F401, a fixture

URL = "/settings/backups/"
RESTORE = f"{URL}restore/"
PASSWORD = "four random words"
whole = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(locking, "WORK", 10)


@pytest.fixture
def server(monkeypatch, data):  # noqa: F811
    """As in the container, with what would run in a process of its own done at once. Gives the signals it sent."""
    signals = []
    monkeypatch.setattr(asking, "possible", lambda: True)
    monkeypatch.setattr(asking.os, "kill", lambda pid, which: signals.append((pid, which)))

    def run(command, input, **_):  # noqa: A002
        assert command[1:][-1] == "prepare_restore" and PASSWORD not in " ".join(command)
        asked = json.loads(input)
        asking.prepare(Path(asked["source"]), asked["password"])
        return type("Done", (), {"returncode": 0})

    monkeypatch.setattr(asking.subprocess, "run", run)
    monkeypatch.setattr(asking.threading, "Thread", lambda target, **_: type("T", (), {"start": staticmethod(target)}))
    return signals


@pytest.fixture
def alex(client, people):
    client.force_login(people["alex"])
    return client


def _step() -> str:
    return asking.now().get("step", "")


def _zip(made) -> bytes:
    return b"".join(backups.zipped(made))


def _packed(files: dict) -> io.BytesIO:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as packed:
        for name, content in files.items():
            packed.writestr(name, content)
    out.seek(0)
    return out


# ---- locking


@pytest.mark.parametrize("size", [0, 1, 65535, 65536, 65537, 200_000])
def test_a_locked_backup_opens_with_its_password_only(size):
    content = os.urandom(size)
    pieces = [content[at : at + 9999] for at in range(0, size, 9999)]
    locked = b"".join(locking.lock(pieces, PASSWORD))
    assert locking.is_locked(io.BytesIO(locked)) and (size < 9 or content not in locked)
    assert b"".join(locking.unlock(io.BytesIO(locked), PASSWORD)) == content
    with pytest.raises(locking.WrongPassword):
        locking.key_of(io.BytesIO(locked), "another password")


def test_a_file_that_age_made_opens():
    made = base64.b64decode(
        "YWdlLWVuY3J5cHRpb24ub3JnL3YxCi0+IHNjcnlwdCBoa1ZvUjJEYUZUN0dIQmRKNlVlTVdBIDE4Cmg1WG0xWVc5b0pYMTZCSUIy"
        "dnRBQkVyQ3YzckNkOEcxdTh1bzZHMk0vbFEKLS0tIHdwYVFjMTIvdGwxaU9DemdHNjY4ODVlZythRGxPTmFMVmU1djBHTE1xRkEK"
        "RrrMhHcR7sr52SqjaQ4iBvKmsc/9ssSyY8GPWNRxBDGdhbACjx8hUxtruA=="
    )  # with: age -p
    assert b"".join(locking.unlock(io.BytesIO(made), PASSWORD)) == b"HoardStuff\n"


def test_a_locked_file_that_was_changed_is_refused():
    locked = b"".join(locking.lock([b"a" * 150_000], PASSWORD))
    step = locking.STEP + locking.TAG
    start = locked.index(b"\n---") + 4 + 45 + 16
    wrong = [
        locked[:-1],  # cut off
        locked[: start + step],  # at the end of a piece
        locked[:start] + locked[start + step :][:step] + locked[start:][:step] + locked[start + 2 * step :],
        locked + b"more",
        locked[:-5] + bytes([locked[-5] ^ 1]) + locked[-4:],
        locked.replace(b"scrypt ", b"scrypt A", 1),
        locked[:60],
    ]  # fmt: skip
    for one in wrong:
        with pytest.raises(backups.Failed):
            b"".join(locking.unlock(io.BytesIO(one), PASSWORD))


def test_a_locked_file_cant_take_all_the_memory():
    locked = b"".join(locking.lock([b"a"], PASSWORD)).replace(b" 10\n", b" 30\n", 1)
    with pytest.raises(backups.Failed, match="memory"):
        locking.key_of(io.BytesIO(locked), PASSWORD)


# ---- what someone sends


@pytest.mark.parametrize(
    "name",
    ["../outside", "a/../../outside", "/outside", "media/../../outside", "a//b", "a\\b", "./a", "media/covers/.."],
)
def test_nothing_gets_out_of_the_folder(tmp_path, name):
    into = tmp_path / "deep/into"
    into.mkdir(parents=True)
    with pytest.raises(backups.Failed):
        unpacking.unpack(_packed({"backup.json": "{}", name: "x"}), into)
    assert not [path for path in tmp_path.rglob("outside")]


def test_what_isnt_in_a_backup_isnt_unpacked(tmp_path, data, settings):  # noqa: F811
    """Such as another database's address, or plugins, which are code."""
    settings.PLUGINS_DIR = data / "plugins"
    into = tmp_path / "into"
    into.mkdir()
    names = [
        "database_url", "restore.json", "backups.json", ".running", ".changes", ".restoring/x",
        "secret_key", "backup_key", "Restore.json", "DATABASE_URL", "database_url.", "database_url ", "DATABA~1",
        "re\u017ftore.json", "backups/x/hoardstuff.db", "Backups/x/hoardstuff.db", "plugins/bad.py",
        "before-restore-1/x", "media/imports/x", "hoardstuff.db-wal",
    ]  # fmt: skip
    good = {"backup.json", "hoardstuff.db", "media/covers/a", "new/b"}
    files = dict.fromkeys(names, "bad") | dict.fromkeys(good, "{}")
    unpacking.unpack(_packed({f"top/{name}": content for name, content in files.items()}), into)
    found = {str(path.relative_to(into)) for path in into.rglob("*") if path.is_file()}
    assert found == good
    assert all((into / name).stat().st_mode & 0o077 == 0 for name in found)


def test_a_link_is_only_a_file(tmp_path):
    link = zipfile.ZipInfo("media")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as packed:
        packed.writestr("backup.json", "{}")
        packed.writestr(link, "/etc")
        packed.writestr("media/passwd", "x")
    with pytest.raises(backups.Failed):  # there is a file where the folder should be
        unpacking.unpack(out, tmp_path)
    assert not (tmp_path / "media").is_symlink()


def test_a_file_that_unpacks_to_more_than_the_disk_holds_stops(tmp_path, monkeypatch):
    usage = iter([10**12, 10**12, 0])
    monkeypatch.setattr(unpacking.shutil, "disk_usage", lambda _: type("U", (), {"free": next(usage)}))
    monkeypatch.setattr(unpacking, "LOOK_EVERY", 1024 * 1024)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as packed:
        packed.writestr("backup.json", "{}")
        packed.writestr("media/huge", bytes(50 * 1024 * 1024))
    with pytest.raises(backups.Failed, match="enough room"):
        unpacking.unpack(out, tmp_path)
    assert (tmp_path / "media/huge").stat().st_size < 5 * 1024 * 1024


@pytest.mark.parametrize("content", [b"", b"PK\x03\x04 rubbish", b"a text", b"age-encryption.org/v1\n-> X25519 abc\n"])
def test_rubbish_is_refused(alex, server, content, data):  # noqa: F811
    before = _files(data)
    alex.post(f"{URL}send/", {"file": SimpleUploadedFile("backup.zip", content or b" ")})
    if _step() == "locked":
        assert "HoardStuff knows" in alex.post(RESTORE, {"password": "x"}).text
        alex.post(RESTORE, {"stop": "1"})
    else:
        assert _step() == "failed" and "wasn't put back" in alex.get(URL).text
    assert _files(data) == before


def _with_database(made, change) -> None:
    with closing(sqlite3.connect(made.path / "hoardstuff.db")) as file:
        change(file)
        file.commit()


@whole
@pytest.mark.parametrize(
    ("sql", "why"),
    [
        ("CREATE TRIGGER t AFTER INSERT ON inventory_item BEGIN DELETE FROM accounts_user; END", "isn't a whole"),
        ("CREATE VIEW v AS SELECT 1", "isn't a whole"),
        ("UPDATE accounts_user SET is_staff = 0", "Nobody in this backup"),
        ("ALTER TABLE accounts_user RENAME TO other", "can't be used|isn't a whole|Nobody"),
        ("DELETE FROM django_migrations", "can't be used"),
        ("INSERT INTO django_migrations (app, name, applied) VALUES ('jobs', '9999_a', '2030-01-01')", "newer version"),
    ],
)  # fmt: skip
def test_a_database_that_would_do_harm_is_refused(book, data, sql, why):  # noqa: F811
    made = making.make("when asked")
    _with_database(made, lambda file: file.execute(sql))
    before = _files(data)
    with pytest.raises(backups.Failed, match=why):
        restoring.prepare(made.path, changed_too=True)
    assert _files(data) == before


def _hide(file, sql: str, instead: str) -> None:
    """Writes a layout that SQLite reads as *sql*, but that doesn't look like it."""
    file.execute(sql)
    file.execute("PRAGMA writable_schema=ON")
    file.execute("UPDATE sqlite_master SET sql = ? WHERE sql = ?", [instead, sql])


@pytest.mark.parametrize(
    "change",
    [
        lambda file: file.execute("CREATE VIRTUAL TABLE a USING fts5(b)"),
        lambda file: _hide(file, "CREATE VIRTUAL TABLE a USING fts5(b)", "CREATE/**/VIRTUAL TABLE a USING fts5(b)"),
        lambda file: _hide(file, "CREATE VIEW a AS SELECT 1", "CREATE  VIEW a AS SELECT 1"),
        lambda file: file.execute("CREATE TABLE a (b, c AS (b + 1))"),
        lambda file: file.execute("CREATE TABLE a (b, c AS (b + 1) STORED)"),
        lambda file: file.execute("CREATE TRIGGER a AFTER INSERT ON fine BEGIN DELETE FROM fine; END"),
        lambda file: file.execute(f"CREATE TABLE a (b, CHECK (b > {'+'.join('1' * 500)}))"),
    ],
)
def test_a_layout_that_does_things_is_never_used(tmp_path, change, monkeypatch):
    """Before even checking the file, since SQLite's own check runs parts of the layout."""
    path = tmp_path / "it is.db"
    with closing(sqlite3.connect(path)) as file:
        file.execute("CREATE TABLE fine (a CHECK (a > 0))")
        file.execute("CREATE UNIQUE INDEX one ON fine (a)")
        file.commit()
        doubting.look(path)
        change(file)
        file.commit()
    with pytest.raises(backups.Failed):
        doubting.look(path)


def test_sqlite_trusts_nothing_in_a_guarded_file(tmp_path):
    with closing(sqlite3.connect(tmp_path / "a.db")) as file:
        file.execute("CREATE TABLE fine (a)")
        file.execute("CREATE VIEW v AS SELECT 1")
        doubting.guard(file)
        with pytest.raises(sqlite3.Error):
            file.execute("SELECT * FROM v")
        file.execute("PRAGMA writable_schema=ON")
        with pytest.raises(sqlite3.Error):
            file.execute("DELETE FROM sqlite_master")


@whole
def test_only_the_rows_of_a_database_are_used(book, data):  # noqa: F811
    """The file that HoardStuff goes on with is one it made, so nothing in the layout of the other counts."""
    made = making.make("when asked")

    def change(file):
        file.execute("CREATE TABLE extra (a)")
        file.execute("CREATE INDEX odd ON inventory_item (upper(title))")
        file.execute("ALTER TABLE accounts_user ADD COLUMN more TEXT DEFAULT 'x'")

    _with_database(made, change)
    restoring.prepare(made.path, changed_too=True)
    with closing(sqlite3.connect(data / ".restoring/hoardstuff.db")) as file:
        layout = " ".join(sql for (sql,) in file.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL"))
        assert file.execute("SELECT title FROM inventory_item").fetchall() == [("The Hobbit",)]
    assert "extra" not in layout and "odd" not in layout and "more" not in layout
    assert [path.name for path in (data / ".restoring").glob("hoardstuff*")] == ["hoardstuff.db"]


@whole
@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE inventory_item SET collection_id = 999",
        "UPDATE inventory_item SET added_at = 'yesterday'",
        "UPDATE inventory_item SET year = 'long ago'",
    ],
)
def test_rows_that_cant_be_are_refused(book, data, sql):  # noqa: F811
    made = making.make("when asked")

    _with_database(made, lambda file: file.execute(sql))
    before = _files(data)
    with pytest.raises(backups.Failed, match="can't be used|damaged"):
        restoring.prepare(made.path, changed_too=True)
    assert _files(data) == before


# ---- whether it was changed since it was made


@pytest.fixture
def made(people, book, data):  # noqa: F811
    return making.make("when asked")


def _about(backup, **changes) -> None:
    path = backup.path / "backup.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **changes}))


def _add_an_admin(made) -> None:
    _with_database(made, lambda file: file.execute("UPDATE accounts_user SET is_staff = 1"))


def _swap_a_picture(made) -> None:
    (made.path / "media/covers/one.webp").unlink()  # a file of its own, not the one that the server has too
    (made.path / "media/covers/one.webp").write_bytes(b"another")


def _hide_it(made) -> None:
    """Changes the database, and the list to match."""
    listed = made.path / sealing.LIST
    before = sealing._digest(made.path / "hoardstuff.db")
    _add_an_admin(made)
    listed.write_text(listed.read_text().replace(before, sealing._digest(made.path / "hoardstuff.db")))


@whole
@pytest.mark.parametrize(
    "change",
    [
        _add_an_admin,
        _swap_a_picture,
        _hide_it,
        lambda made: (made.path / "tls/certificate.pem").unlink(),
        lambda made: (made.path / sealing.LIST).unlink(),
        lambda made: _about(made, made="2020-01-01T00:00:00+00:00"),
        lambda made: _about(made, seal=None),
        lambda made: _about(made, seal="é"),
    ],
)
def test_a_backup_that_was_changed_is_refused(made, data, change):  # noqa: F811
    change(made)
    before = _files(data)
    with pytest.raises(backups.Failed, match="somebody changed it, or it is damaged"):
        restoring.prepare(made.path)
    assert not (data / ".restoring").exists()
    assert _files(data) == before


@whole
def test_what_was_added_to_a_backup_stays_behind(made, data):  # noqa: F811
    (made.path / "media/covers/more.webp").write_bytes(b"more")
    assert restoring.prepare(made.path)["seal"] == sealing.AS_MADE
    assert {path.name for path in (data / ".restoring/media/covers").iterdir()} == {"one.webp"}


@whole
def test_one_from_elsewhere_isnt_known_but_damage_is_seen(made, data, alex, server):  # noqa: F811
    (data / sealing.KEY).write_text("another server's")
    alex.post(RESTORE, {"name": made.name})
    assert "can't tell" in alex.get(RESTORE).text
    asking.stop()
    _swap_a_picture(made)
    with pytest.raises(backups.Failed, match=r"covers/one\.webp is wrong"):
        restoring.prepare(made.path)


@whole
def test_the_password_speaks_for_a_locked_one(made, data, alex, server):  # noqa: F811
    (data / sealing.KEY).unlink()
    content = b"".join(locking.lock([_zip(made)], PASSWORD))
    alex.post(f"{URL}send/", {"file": SimpleUploadedFile("backup.zip.age", content)})
    alex.post(RESTORE, {"password": PASSWORD})
    assert "Not since it was locked" in alex.get(RESTORE).text


@whole
def test_an_older_backup_without_a_list_still_goes(made):
    (made.path / sealing.LIST).unlink()
    about = json.loads((made.path / "backup.json").read_text())
    (made.path / "backup.json").write_text(json.dumps({k: v for k, v in about.items() if not k.startswith("seal")}))
    (made.path / "secret_key").write_text("from then")
    assert restoring.prepare(made.path)["seal"] == sealing.UNKNOWN
    assert not (restoring.here(restoring.WORK) / "secret_key").exists()


@whole
def test_the_keys_of_the_server_are_never_in_a_backup(made, data):  # noqa: F811
    content = b"".join(path.read_bytes() for path in made.path.rglob("*") if path.is_file())
    assert (data / sealing.KEY).read_bytes() not in content and (data / sealing.KEY).stat().st_mode & 0o077 == 0
    assert not {path.name for path in made.path.rglob("*")} & {"secret_key", sealing.KEY}


@whole
def test_the_list_reads_a_shared_file_once_unless_it_was_written_to(made, data, monkeypatch):  # noqa: F811
    read, real = [], sealing._digest
    monkeypatch.setattr(sealing, "_digest", lambda path: read.append(path.name) or real(path))
    making.make("when asked")
    assert "one.webp" not in read and "hoardstuff.db" in read
    (data / "media/covers/one.webp").write_bytes(b"written over")
    again = making.make("when asked")
    assert "one.webp" in read and restoring.prepare(again.path)["seal"] == sealing.AS_MADE


def test_the_list_is_what_sha256sum_reads(tmp_path):
    tmp_path = tmp_path / "files"
    tmp_path.mkdir()
    for name in ("plain", "with space", "new\nline", "back\\slash"):
        (tmp_path / name).write_text(name)
    sealing.write_list(tmp_path)
    done = subprocess.run(["sha256sum", "-c", sealing.LIST], cwd=tmp_path, capture_output=True, check=False)
    assert done.returncode == 0 and done.stdout.count(b"OK") == 4


@whole
def test_whoever_runs_the_server_only_in_the_backup_is_named(made, alex, server):
    User.objects.create_user("mallory", password="x", name="Alex", is_staff=True)
    later = making.make("when asked")
    User.objects.filter(username="mallory").delete()
    alex.post(RESTORE, {"name": later.name})
    page = alex.get(RESTORE).text
    assert "Alex (mallory)" in page and "don't run this server now" in page
    asking.stop()
    alex.post(RESTORE, {"name": made.name})
    assert "don't run this server now" not in alex.get(RESTORE).text


# ---- the pages


def test_only_who_runs_the_server_gets_in_and_after_confirming(client, people, server):
    _pretend(timezone.now())
    name = backups.every()[0].name
    addresses = [(RESTORE, {"name": name}), (f"{URL}send/", {"file": SimpleUploadedFile("a.zip", b"x")})]
    client.force_login(people["robin"])
    for address, sent in addresses:
        assert client.post(address, sent).status_code == 403
    assert client.get(RESTORE).status_code == client.get(f"{URL}{name}/").status_code == 403
    client.force_login(people["alex"])
    session = client.session
    session["confirmed_at"] = 0
    session.save()
    for address, sent in addresses:
        assert client.post(address, sent).url == reverse("confirm")
    late = client.post(f"{URL}send/", {"file": SimpleUploadedFile("a.zip", bytes(2 * 1024 * 1024))})
    assert late.status_code == 413 and "show that it's you" in late.text
    assert not _step() and not server


@whole
def test_a_download_can_be_locked(alex, book):
    made = making.make("when asked")
    address = f"{URL}{made.name}/"
    assert "If you lose this password" in alex.get(address).text
    assert "at least 10" in alex.post(address, {"password": "short", "again": "short"}).text
    assert "the same" in alex.post(address, {"password": PASSWORD, "again": "something else"}).text
    assert "the same" in alex.post(address, {"password": "", "again": "something else"}).text
    answer = alex.post(address, {"password": PASSWORD, "again": PASSWORD})
    assert answer["Content-Disposition"].endswith('.zip.age"')
    content = b"".join(answer.streaming_content)
    with zipfile.ZipFile(io.BytesIO(b"".join(locking.unlock(io.BytesIO(content), PASSWORD)))) as packed:
        assert packed.read(f"{made.name}/media/covers/one.webp") == b"picture"


def _put_in() -> None:
    """What docker/entrypoint.py does once the pages have stopped."""
    with restoring.stopped():
        restoring.put_in()


@whole
@pytest.mark.parametrize("way", ["kept", "sent", "locked", "folder"])
def test_the_whole_way(alex, book, server, data, way):  # noqa: F811
    if connection.vendor == "sqlite":
        (data / "hoardstuff.db").write_bytes(b"what was here")
    Place.objects.create(name="Attic", user=User.objects.get(username="alex"))  # may not be without its person
    made = making.make("when asked")
    if way == "kept":
        alex.post(RESTORE, {"name": made.name})
    elif way == "folder":
        (backups.folder() / "mine.zip").write_bytes(_zip(made))
        assert "mine.zip" in alex.get(URL).text
        alex.post(RESTORE, {"file": "mine.zip"})
    else:
        content = b"".join(locking.lock([_zip(made)], PASSWORD)) if way == "locked" else _zip(made)
        alex.post(f"{URL}send/", {"file": SimpleUploadedFile("backup.zip", content)})
    if way == "locked":
        assert _step() == "locked" and "Password of the backup" in alex.get(RESTORE).text
        assert "the password of this backup" in alex.post(RESTORE, {"password": "wrong"}).text
        alex.post(RESTORE, {"password": PASSWORD})
        assert PASSWORD not in (data / "restore.json").read_text()
    assert _step() == "ready"
    _change_everything(data)
    changed = _files(data)
    page = alex.get(RESTORE).text
    assert "Alex" in page and "Nothing is changed yet" in page

    key = asking.now()["key"]
    assert "Tick the box" in alex.post(RESTORE, {"key": key}).text
    alex.post(RESTORE, {"key": "another", "sure": "1"})
    assert not server and _files(data) == changed
    answer = alex.post(RESTORE, {"key": key, "sure": "1"})
    assert answer.status_code == 503 and "stops for a moment" in answer.text
    assert server == [(os.getppid(), signal.SIGTERM)] and _files(data).items() >= {"secret_key": b"other"}.items()
    assert alex.get(RESTORE).status_code == 503

    _put_in()
    assert _present(data) == {"The Hobbit"}
    assert (data / "media/covers/one.webp").read_bytes() == b"picture" and (data / "secret_key").read_text() == "other"
    assert not (data / "media/covers/two.webp").exists()
    assert not [path.name for path in data.glob(".restoring*") if path.name != ".restoring-opening"]
    assert not list(data.glob("before-restore-*"))
    kept = backups.every()[0]
    assert kept.why == backups.BEFORE_ANOTHER and (kept.path / "media/covers/two.webp").read_bytes() == b"newer"
    if way == "folder":
        assert (backups.folder() / "mine.zip").exists()
    if connection.vendor != "sqlite":  # there the tests' own database stays as it is
        alex.force_login(User.objects.get(username="alex"))
    assert "The backup is put back" in (page := alex.get(URL).text) and "What was here before" in page
    alex.post(URL, {"action": "seen"})
    assert not _step()


@whole
def test_whoever_was_signed_in_then_isnt_now(alex, book, data):  # noqa: F811
    assert Session.objects.exists()
    restoring.prepare(making.make("when asked").path)
    with closing(sqlite3.connect(data / ".restoring/hoardstuff.db")) as file:
        for table in ("django_session", "accounts_device"):
            assert file.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


@whole
def test_saying_no_leaves_nothing_behind(alex, book, server, data):  # noqa: F811
    made = making.make("when asked")
    before = _files(data)
    alex.post(RESTORE, {"name": made.name})
    assert "Go on with it" in alex.get(URL).text
    alex.post(RESTORE, {"stop": "1"})
    assert not _step() and _files(data) == before
    assert alex.post(RESTORE, {"name": "../../etc"}).status_code == 404
    assert alex.post(RESTORE, {"file": "../secret_key"}).status_code == 404


@whole
def test_nobody_waits_for_ever(alex, book, server, data):  # noqa: F811
    alex.post(RESTORE, {"name": making.make("when asked").name})
    asking.forget()
    assert _step() == "ready"
    backups.note(backups.RESTORE_STATE, asked=time.time() - asking.WAITS - 1)
    asking.forget()
    assert not _step() and not (data / restoring.WORK).exists()
    backups.note(backups.RESTORE_STATE, step="opening", asked=time.time() - 1000)
    assert _step() == "failed" and "Something stopped it" in alex.get(URL).text


@whole
def test_a_start_forgets_what_nobody_said_yes_to(alex, book, server, data):  # noqa: F811
    alex.post(RESTORE, {"name": making.make("when asked").name})
    (data / f"{restoring.SENT}-half").write_bytes(b"cut off")
    restoring.leave()
    assert not _step() and not list(data.glob(".restoring-*half")) and not (data / restoring.WORK).exists()
    backups.note(backups.RESTORE_STATE, step="opening", asked=time.time())
    restoring.leave()
    assert _step() == "failed"


def test_without_the_container_there_is_the_command(alex, monkeypatch):
    _pretend(timezone.now())
    page = alex.get(URL).text
    assert "docker compose run --rm hoardstuff restore" in page and 'type="file"' not in page
    alex.post(RESTORE, {"name": backups.every()[0].name})
    assert not _step()


# ---- on a new server, before there is an account

CHOOSE, SETUP_RESTORE = "/setup/backup/", "/setup/backup/restore/"
SEND = f"{CHOOSE}send/"


@pytest.fixture
def settled(monkeypatch):
    """The data folder of these tests names another database than they use."""
    monkeypatch.setattr(databases, "changing", lambda: False)


@pytest.fixture
def new(client, server, book, data, settled):  # noqa: F811
    """A backup of a server that is gone, as a file, and a browser that gave the code of a new one."""
    siteconfig.save("url", "https://things.example.org")
    siteconfig.save("https_only", "true")
    content = _zip(making.make("when asked"))
    Item.everything.all().delete()
    Collection.objects.all().delete()
    User.objects.all().delete()
    siteconfig.save("https_only", "")
    for path in data.iterdir():
        if path.name != "secret_key":
            restoring.shutil.rmtree(path) if path.is_dir() else path.unlink()
    backups.folder().mkdir()
    client.post(reverse("setup"), {"code": access.setup_code()})
    return client, content


def _sent(content: bytes) -> dict:
    return {"file": SimpleUploadedFile("backup.zip", content)}


@pytest.mark.django_db
def test_a_stranger_cant_put_a_backup_back(client, server, data, settled):  # noqa: F811
    large = bytes(2 * 1024 * 1024)
    for address in (CHOOSE, SETUP_RESTORE):
        assert client.get(address).url == client.post(address, {"name": "x", "sure": "1"}).url == reverse("setup")
    assert client.post(SEND, _sent(b"x")).url == reverse("setup")
    assert client.post(SEND, _sent(large)).status_code == 413
    client.cookies["setup"] = "open"
    assert client.post(SEND, _sent(large)).status_code == 413
    assert not _step() and not list(data.glob(".restoring*"))


def test_the_code_opens_nothing_once_there_is_an_account(client, server, people, data, settled):  # noqa: F811
    client.post(reverse("setup"), {"code": access.setup_code()})
    answer = client.get(reverse("home"))
    access.remember_code(answer)
    client.cookies["setup"] = answer.cookies["setup"].value
    for address in (CHOOSE, SETUP_RESTORE, SEND):
        assert client.post(address, {**_sent(b"x"), "name": "x", "sure": "1"}).url == "/"
    assert client.post(SEND, _sent(bytes(2 * 1024 * 1024))).status_code == 413
    assert not _step()


@whole
@pytest.mark.parametrize("files_left", [False, True])
def test_a_new_server_starts_with_a_backup(new, server, data, files_left):  # noqa: F811
    client, content = new
    assert CHOOSE in client.get(reverse("setup_server")).text
    if files_left:
        (data / "media/files").mkdir(parents=True)
        (data / "media/files/receipt.pdf").write_bytes(b"its database is gone")
    assert SEND in client.get(CHOOSE).text
    assert client.post(SEND, _sent(content)).url == SETUP_RESTORE
    page = client.get(SETUP_RESTORE).text
    assert "Alex" in page and "new server" in page and "sends everyone to" in page
    assert asking.now()["only_at"] == "https://things.example.org"
    assert client.get(CHOOSE).url == SETUP_RESTORE
    key = asking.now()["key"]
    assert "Tick the box" in client.post(SETUP_RESTORE, {"key": key}).text and not server
    answer = client.post(SETUP_RESTORE, {"key": key, "sure": "1"})
    assert (
        answer.status_code == 503 and f'data-next="{CHOOSE}"' in answer.text and "what is here now" not in answer.text
    )
    assert server == [(os.getppid(), signal.SIGTERM)]
    # Nobody can make an account that would be gone in a moment.
    assert client.post(reverse("setup_account"), {"username": "late"}).status_code == 503

    _put_in()
    assert (data / "media/covers/one.webp").read_bytes() == b"picture"
    assert (data / "secret_key").read_text() == "key" and not backups.every()
    left = [path / "media/files/receipt.pdf" for path in data.glob("before-restore-*")]
    assert [path.read_bytes() for path in left] == ([b"its database is gone"] if files_left else [])
    if connection.vendor == "sqlite":  # there the tests' own database stays as it is
        assert _present(data) == {"The Hobbit"}
        User.objects.create_user("alex", password="x", name="Alex", is_staff=True, email="alex@example.org")
    look = client.get(CHOOSE, headers={"X-Only-Looking": "1"})  # closed.js, before it opens the page
    assert look.url == URL and "setup" not in look.cookies
    answer = client.get(CHOOSE)
    assert answer.url == URL and not answer.cookies["setup"].value
    page = client.get(URL, follow=True).text
    assert "Sign in with the password you had" in page and "asked for it" not in page
    assert client.get(CHOOSE).url == "/"
    client.force_login(User.objects.get(username="alex"))
    page = client.get(URL).text
    assert "The backup is put back" in page and "asked for it" not in page
    assert ("before-restore-" in page) == files_left


@whole
def test_what_goes_wrong_on_a_new_server_is_told_there(new, server, data):  # noqa: F811
    client, content = new
    assert "Choose a file" in client.post(SEND, {}, follow=True).text
    client.post(SEND, _sent(b"rubbish"))
    assert _step() == "failed" and "wasn&#x27;t put back" in client.get(CHOOSE).text.replace("'", "&#x27;")
    client.post(SEND, _sent(b"".join(locking.lock([content], PASSWORD))))
    assert "Password of the backup" in client.get(SETUP_RESTORE).text
    client.post(SETUP_RESTORE, {"password": PASSWORD})
    assert "Not since it was locked" in client.get(SETUP_RESTORE).text
    assert client.post(SETUP_RESTORE, {"stop": "1"}).url == CHOOSE
    assert not _step() and "Put a backup back" in client.get(CHOOSE).text


@whole
def test_backups_on_another_disk_are_offered(new, server, data):  # noqa: F811
    client, content = new
    (backups.folder() / "mine.zip").write_bytes(content)
    assert "mine.zip" in client.get(CHOOSE).text
    client.post(SETUP_RESTORE, {"file": "mine.zip"})
    assert _step() == "ready"
    account = {"name": "Sam", "username": "sam", "password": "a-long-secret", "address": "sam@example.org"}
    assert client.post(reverse("setup_account"), account).url == reverse("setup_ready")
    assert not _step() and not (data / restoring.WORK).exists()


# ---- being cut off


class PowerCut(BaseException):
    pass


def _ready(made) -> None:
    restoring.prepare(made.path)
    restoring.begin()


@whole
def test_a_power_cut_at_any_moment_loses_nothing(book, data, monkeypatch, tmp_path):  # noqa: F811
    if connection.vendor == "sqlite":
        (data / "hoardstuff.db").write_bytes(b"what was here")
    made = making.make("when asked")
    monkeypatch.setattr(making, "make", lambda why: made)
    now = _files(data)
    _ready(made)
    ready = restoring.shutil.copytree(data / ".restoring", tmp_path / "ready")  # making it ready takes a while
    with restoring.stopped():
        restoring.put_in()
    after, real = _files(data), os.rename

    kept = making.LEFT_OUT - {"hoardstuff.db"}
    for cut in range(1, 30):
        for path in data.iterdir():
            if path.name != "backups":
                restoring.shutil.rmtree(path) if path.is_dir() else path.unlink()
        for name, content in now.items():
            (data / name).parent.mkdir(parents=True, exist_ok=True)
            (data / name).write_bytes(content if name in kept else content + b"!")
        restoring.shutil.copytree(ready, data / ".restoring")
        restoring.begin()
        moved = []

        def rename(source, target, cut=cut, moved=moved):
            moved.append(source)
            if len(moved) == cut:
                raise PowerCut
            real(source, target)

        monkeypatch.setattr(os, "rename", rename)
        try:
            with restoring.stopped():
                restoring.put_in()
        except PowerCut:
            monkeypatch.setattr(os, "rename", real)
            with restoring.stopped():
                restoring.put_in()
        else:
            break
        assert _comparable(_files(data)) == _comparable(after), cut
    assert cut > 4


def _comparable(files: dict) -> dict:
    """The database has the time of its last migration in it."""
    return {name: content if name != "hoardstuff.db" else b"" for name, content in files.items()}


@whole
def test_one_that_never_gets_done_is_taken_back(book, data, monkeypatch):  # noqa: F811
    made = making.make("when asked")
    _change_everything(data)
    before = _files(data)
    _ready(made)
    real, moved = os.rename, []

    def rename(source, target):
        moved.append(source)
        if len(moved) == 3:
            raise PowerCut
        real(source, target)

    monkeypatch.setattr(os, "rename", rename)
    with pytest.raises(PowerCut):
        restoring.put_in()
    monkeypatch.setattr(os, "rename", real)
    backups.note(backups.RESTORE_STATE, tries=restoring.MOST_TRIES)
    with pytest.raises(backups.Failed, match="stopped it each time.*Nothing was changed"):
        restoring.put_in()
    assert _files(data) == before and _step() == "failed"
    assert Item.objects.get().title == "Changed"


@whole
def test_a_present_that_cant_be_kept_stops_it(book, data, monkeypatch):  # noqa: F811
    made = making.make("when asked")
    _change_everything(data)
    before = _files(data)
    _ready(made)
    monkeypatch.setattr(making, "SPARE", 1 << 60)
    with pytest.raises(backups.Failed, match="enough room"):
        restoring.put_in()
    assert _files(data) == before


@whole
def test_the_oldest_isnt_forgotten_while_it_is_put_back(book, monkeypatch):
    from hoardstuff import siteconfig

    siteconfig.save("backup_keep", "1")
    _pretend(timezone.now() - timedelta(hours=1))
    making.make(backups.BEFORE_ANOTHER)
    assert len(backups.every()) == 2


@whole
@pytest.mark.skipif(connection.vendor == "sqlite", reason="its database is a file like the others")
def test_the_other_database_refuses_and_everything_stays(book, data, monkeypatch):  # noqa: F811
    made = making.make("when asked")
    _change_everything(data)
    before = _files(data)
    _ready(made)

    def everything(*_):
        raise restoring.copying.Failed("It doesn't take that")

    monkeypatch.setattr(restoring.copying, "everything", everything)
    with pytest.raises(backups.Failed, match="doesn't take that"):
        restoring.put_in()
    assert _files(data) == before and Item.objects.get().title == "Changed"


# ---- stopping and starting


def test_the_main_process_starts_over_only_when_asked(tmp_path, monkeypatch):
    ran = []
    monkeypatch.setattr(serving.os, "execvp", lambda *command: ran.append(command))
    monkeypatch.setattr(serving.os, "closerange", lambda *_: None)
    monkeypatch.setenv("HOARDSTUFF_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HOARDSTUFF_ENTRYPOINT", "/app/entrypoint.py")
    arbiter = type("Arbiter", (), {"log": type("Log", (), {"info": staticmethod(lambda *_: None)})})
    for content in (None, "", "[]", "3", '{"step": "ready"}'):
        if content is not None:
            (tmp_path / "restore.json").write_text(content)
        serving.on_exit(arbiter)
    assert not ran
    (tmp_path / "restore.json").write_text('{"step": "go"}')
    serving.on_exit(arbiter)
    assert ran == [("python3", ["python3", "/app/entrypoint.py"])]


def test_the_main_process_doesnt_load_the_settings():
    look = "import sys, hoardstuff.serving; print([name for name in sys.modules if name == 'hoardstuff.settings'])"
    assert subprocess.run([sys.executable, "-c", look], capture_output=True, text=True).stdout.strip() == "[]"


def test_every_page_says_so_meanwhile(db):
    with closed.sign({0: False}) as (server,):
        address = f"http://127.0.0.1:{server.server_address[1]}"
        assert urllib.request.urlopen(f"{address}/health/", timeout=5).read() == b"ok"
        with pytest.raises(urllib.error.HTTPError) as told:
            urllib.request.urlopen(f"{address}/collections/1/<script>", timeout=5)
        page = told.value.read().decode()
    assert told.value.code == 503 and "A backup is being put back" in page and "&lt;" not in page.split("<script>")[1]
