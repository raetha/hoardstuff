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

from hoardstuff import backups, serving
from hoardstuff.accounts.models import User
from hoardstuff.backups import asking, closed, locking, making, restoring, unpacking
from hoardstuff.inventory.models import Item, Place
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
        "backups/x/hoardstuff.db", "plugins/bad.py", "before-restore-1/x", "media/imports/x", "hoardstuff.db-wal",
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
        restoring.prepare(made.path)
    assert _files(data) == before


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
    assert (data / "media/covers/one.webp").read_bytes() == b"picture" and (data / "secret_key").read_text() == "key"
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


# ---- being cut off


class PowerCut(BaseException):
    pass


def _ready(made) -> None:
    restoring.prepare(made.path)
    restoring.begin()


@whole
def test_a_power_cut_at_any_moment_loses_nothing(book, data, monkeypatch):  # noqa: F811
    if connection.vendor == "sqlite":
        (data / "hoardstuff.db").write_bytes(b"what was here")
    made = making.make("when asked")
    monkeypatch.setattr(making, "make", lambda why: made)
    now = _files(data)
    _ready(made)
    with restoring.stopped():
        restoring.put_in()
    after, real = _files(data), os.rename
    assert after["secret_key"] == b"key" and now["secret_key"] == b"key"

    for cut in range(1, 30):
        for path in data.iterdir():
            if path.name != "backups":
                restoring.shutil.rmtree(path) if path.is_dir() else path.unlink()
        for name, content in now.items():
            (data / name).parent.mkdir(parents=True, exist_ok=True)
            (data / name).write_bytes(content if name == "database_url" else content + b"!")
        _ready(made)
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
            if not (data / "secret_key").exists():
                (data / "secret_key").write_text("a new one, made by the start")
            with restoring.stopped():
                restoring.put_in()
        else:
            break
        assert _comparable(_files(data)) == _comparable(after), cut
    assert cut > 6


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
