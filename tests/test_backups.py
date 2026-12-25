"""Making backups, looking after them, and putting one back. What is backed up is the tests' own database."""

import io
import json
import os
import sqlite3
import time
import zipfile
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from django.conf import settings
from django.core.management import CommandError, call_command
from django.db import connection
from django.db.backends.base.base import BaseDatabaseWrapper
from django.urls import reverse
from django.utils import timezone

from hoardstuff import backups, siteconfig
from hoardstuff.accounts.models import User
from hoardstuff.backups import making, restoring, schedule
from hoardstuff.inventory.models import Item

URL = "/settings/backups/"
whole = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def data(settings, tmp_path, monkeypatch, django_db_blocker):
    """A data folder with a picture in it. Copying needs databases that the tests don't know."""
    monkeypatch.setattr(BaseDatabaseWrapper, "ensure_connection", django_db_blocker._real_ensure_connection)
    monkeypatch.setattr(making, "SPARE", 0)
    settings.DATA_DIR = tmp_path / "data"
    settings.MEDIA_ROOT = settings.DATA_DIR / "media"
    settings.BACKUPS_DIR = settings.DATA_DIR / "backups"
    (settings.MEDIA_ROOT / "covers").mkdir(parents=True)
    (settings.MEDIA_ROOT / "covers/one.webp").write_bytes(b"picture")
    (settings.DATA_DIR / "secret_key").write_text("key")
    (settings.DATA_DIR / "database_url").write_text("postgres://a:b@db/hoard")  # never in a backup
    (settings.DATA_DIR / "tls").mkdir()
    (settings.DATA_DIR / "tls/certificate.pem").write_text("certificate")
    return settings.DATA_DIR


@pytest.fixture
def started(monkeypatch):
    """Notes the backups that would be made in a process of their own."""
    runs = []
    monkeypatch.setattr(schedule, "start", lambda **how: runs.append(how))
    return runs


def _pretend(made: datetime, name=None) -> None:
    path = backups.folder() / (name or backups.name_for(made))
    path.mkdir(parents=True)
    about = {"made": made.isoformat(), "why": "when asked", "version": "1", "things": 1, "people": 1, "size": 10}
    (path / backups.ABOUT).write_text(json.dumps(about))


def _titles(database) -> set:
    with closing(sqlite3.connect(database)) as file:
        return {title for (title,) in file.execute("SELECT title FROM inventory_item")}


def _stop_the_clock(monkeypatch):
    """Gives every backup a second of its own."""
    start, passed = timezone.now(), iter(range(1000))
    monkeypatch.setattr(making.timezone, "now", lambda: start + timedelta(seconds=next(passed)))


# ---- making one


@whole
def test_a_backup_is_a_whole_data_folder(book, data):
    (data / "something-new").mkdir()
    (data / "something-new/file").write_text("also mine")
    (data / "before-restore-2026").mkdir()
    (data / "media/imports").mkdir()  # an export that waits to be brought back can be huge
    (data / "media/imports/upload.zip").write_bytes(b"waits")
    made = making.make("when asked")
    assert (made.things, made.people) == (1, 3)
    files = {str(path.relative_to(made.path)) for path in made.path.rglob("*") if path.is_file()}
    assert files == {
        "backup.json", "files.sha256", "hoardstuff.db", "tls/certificate.pem", "media/covers/one.webp",
        "something-new/file",
    }  # fmt: skip
    assert _titles(made.path / "hoardstuff.db") == {"The Hobbit"}
    assert made.path.stat().st_mode & 0o077 == 0 and backups.folder().stat().st_mode & 0o077 == 0
    assert backups.every() == [made] and backups.state()["error"] == ""


@whole
def test_what_didnt_change_takes_no_room_and_changes_stay_apart(book, data, monkeypatch):
    _stop_the_clock(monkeypatch)
    (data / "tls/other").write_text("other")
    first = making.make("when asked").path
    (data / "tls/certificate.pem").write_text("a newer certificate")
    second = making.make("when asked").path
    picture = "media/covers/one.webp"
    assert os.path.samefile(first / picture, data / picture) and os.path.samefile(first / picture, second / picture)
    assert os.path.samefile(first / "tls/other", second / "tls/other")
    assert not os.path.samefile(data / "tls/other", second / "tls/other")  # it could be written to
    assert (first / "tls/certificate.pem").read_text() == "certificate"
    assert (second / "tls/certificate.pem").read_text() == "a newer certificate"


@whole
def test_it_copies_where_files_cant_be_linked(book, data, monkeypatch):
    monkeypatch.setattr(os, "link", lambda *_: (_ for _ in ()).throw(PermissionError("no links here")))
    assert (making.make("when asked").path / "media/covers/one.webp").read_bytes() == b"picture"


@whole
def test_the_oldest_go(book, monkeypatch):
    _stop_the_clock(monkeypatch)
    siteconfig.save("backup_keep", "2")
    made = [making.make("when asked") for _ in range(3)]
    assert [one.name for one in backups.every()] == [made[2].name, made[1].name]


@whole
def test_a_failure_is_told_and_leaves_the_others_alone(book, data, monkeypatch):
    _pretend(timezone.now() - timedelta(hours=1))
    monkeypatch.setattr(making, "SPARE", 1 << 60)
    with pytest.raises(CommandError, match="enough room"):
        call_command("backup")
    assert len(backups.every()) == 1 and not (backups.folder() / making.PART).exists()
    assert schedule.worry() == "The last backup failed. There isn't enough room on the disk."
    monkeypatch.setattr(making, "SPARE", 0)
    call_command("backup")
    assert schedule.worry() == ""


@whole
def test_only_one_at_a_time(book):
    backups.folder().mkdir()
    with backups.alone() as free:
        assert free and backups.busy()
        assert making.make("when asked") is None
    assert not backups.busy()


@whole
@pytest.mark.skipif(connection.vendor != "sqlite", reason="only made for SQLite")
def test_one_is_made_before_an_update(book, monkeypatch):
    making.before_an_update()
    assert not backups.every()
    monkeypatch.setattr(making.MigrationExecutor, "migration_plan", lambda *_: ["something"])
    siteconfig.save("backup_every", "never")
    making.before_an_update()
    assert not backups.every()
    siteconfig.save("backup_every", "week")
    making.before_an_update()
    assert [one.why for one in backups.every()] == ["before an update"]


# ---- when


def _at(day: int, hour: int) -> datetime:
    return datetime(2027, 3, day, hour, 30, tzinfo=timezone.get_default_timezone())


@pytest.mark.parametrize(
    ("every", "made", "now", "due"),
    [
        ("day", _at(10, 3), _at(10, 23), False),
        ("day", _at(10, 3), _at(11, 2), False),
        ("day", _at(10, 3), _at(11, 3), True),
        ("day", _at(10, 3), _at(14, 1), True),  # it was off for days
        ("day", _at(10, 12), _at(11, 3), True),  # one that was asked for at noon
        ("week", _at(10, 3), _at(16, 3), False),
        ("week", _at(10, 3), _at(17, 3), True),
        ("never", _at(10, 3), _at(30, 3), False),
    ],
)
def test_when_the_next_is_due(people, every, made, now, due):
    siteconfig.save("backup_every", every)
    _pretend(made)
    assert schedule.due(now) is due


def test_the_first_needs_an_account_and_a_failure_waits(db, people):
    assert schedule.due()
    backups.note(tried=time.time() - 60, error="No room")
    assert not schedule.due()
    backups.note(tried=time.time() - schedule.RETRY_AFTER)
    assert schedule.due()
    User.objects.all().delete()
    assert not schedule.due()


def test_only_who_runs_the_server_hears_of_old_backups(client, people):
    _pretend(timezone.now() - timedelta(days=5))
    for name, hears in (("alex", True), ("robin", False)):
        client.force_login(people[name])
        assert ("Backups need a look" in client.get(reverse("home")).text) is hears
    siteconfig.save("backup_every", "week")
    assert schedule.worry() == ""


def test_a_server_without_backups_is_warned_after_two_days(people):
    assert schedule.worry() == ""
    User.objects.update(date_joined=timezone.now() - timedelta(days=3))
    assert schedule.worry() == "There is no backup yet."
    siteconfig.save("backup_every", "never")
    assert schedule.worry() == ""


# ---- the page


def test_only_who_runs_the_server_gets_in_and_after_confirming(client, people, started):
    _pretend(timezone.now())
    name = backups.every()[0].name
    client.force_login(people["robin"])
    assert client.get(URL).status_code == 403
    assert client.post(f"{URL}{name}/").status_code == 403
    client.force_login(people["alex"])
    session = client.session
    session["confirmed_at"] = 0
    session.save()
    assert client.post(f"{URL}{name}/").url == client.post(URL, {"action": "now"}).url == reverse("confirm")
    assert not started


def test_asking_and_setting(client, people, started):
    client.force_login(people["alex"])
    client.post(URL, {"action": "now"})
    assert started == [{"asked": True}]
    client.post(URL, {"backup_every": "week", "backup_hour": "22", "backup_keep": "3"})
    assert (schedule.days(), schedule.hour(), schedule.kept()) == (7, 22, 3)
    for wrong in ({"backup_keep": "0"}, {"backup_keep": "many"}, {"backup_hour": "25"}, {"backup_every": "hour"}):
        client.post(URL, wrong)
    assert (schedule.days(), schedule.hour(), schedule.kept()) == (7, 22, 3)


@whole
def test_download(client, people, book):
    made = making.make("when asked")
    client.force_login(people["alex"])
    assert made.name in client.get(URL).text
    answer = client.post(f"{URL}{made.name}/")
    with zipfile.ZipFile(io.BytesIO(b"".join(answer.streaming_content))) as packed:
        assert packed.testzip() is None
        assert packed.read(f"{made.name}/media/covers/one.webp") == b"picture"
        assert packed.read(f"{made.name}/hoardstuff.db") == (made.path / "hoardstuff.db").read_bytes()
    assert client.post(f"{URL}hoardstuff-2020-01-01-000000/").status_code == 404


# ---- putting one back


def _present(data) -> set:
    """The things on the server after a restore: its database is a new file with SQLite."""
    if connection.vendor == "sqlite":
        return _titles(data / "hoardstuff.db")
    return set(Item.objects.values_list("title", flat=True))


def _files(data) -> dict:
    """What is in every file but the backups and what HoardStuff notes about them."""
    apart = {"backups", "restore.json", "backups.json", ".running", ".changes", ".restoring-opening"}
    paths = [path for path in data.rglob("*") if path.relative_to(data).parts[0] not in apart and path.is_file()]
    return {str(path.relative_to(data)): path.read_bytes() for path in paths}


def _change_everything(data) -> None:
    Item.objects.update(title="Changed")
    (data / "media/covers/one.webp").unlink()
    (data / "media/covers/two.webp").write_bytes(b"newer")
    (data / "secret_key").write_text("other")


@whole
@pytest.mark.parametrize("zipped", [False, True])
def test_everything_comes_back(book, data, zipped, capsys):
    if connection.vendor == "sqlite":
        (data / "hoardstuff.db").write_bytes(b"what was here")
    made = making.make("when asked")
    if zipped:
        content = b"".join(backups.zipped(made))
        (backups.folder() / f"{made.name}.zip").write_bytes(content)
        restoring.shutil.rmtree(made.path)
    _change_everything(data)
    call_command("restore", made.name)
    assert _present(data) == {"The Hobbit"}
    assert (data / "media/covers/one.webp").read_bytes() == b"picture"
    assert not (data / "media/covers/two.webp").exists()
    assert (data / "secret_key").read_text() == "other"  # a server keeps its own
    assert "exactly as this server made it" in capsys.readouterr().out
    (aside,) = data.glob("before-restore-*")
    assert (aside / "media/covers/two.webp").read_bytes() == b"newer"
    if connection.vendor == "sqlite":
        assert (aside / "hoardstuff.db").read_bytes() == b"what was here"
    else:
        assert backups.every()[0].why == "before putting another back"
    assert not list(data.glob(".restoring*")) and not (data / "restore.json").exists()


@whole
def test_a_backup_from_an_older_version_is_brought_up_to_date(book, data, capsys):
    made = making.make("when asked")
    with closing(sqlite3.connect(made.path / "hoardstuff.db")) as file:
        file.execute("DELETE FROM django_migrations WHERE app = 'jobs'")
        file.execute("DROP TABLE jobs_job")
        file.commit()
    with pytest.raises(backups.Failed, match="somebody changed it"):
        restoring.restore(made.name)
    call_command("restore", made.name, even_if_changed=True)
    assert _present(data) == {"The Hobbit"}
    assert "You asked to use it all the same" in capsys.readouterr().out


@whole
def test_what_cant_be_put_back_changes_nothing(book, data):
    made = making.make("when asked")
    before = sorted(data.rglob("*"))

    def refused(name, why):
        with pytest.raises(CommandError, match=why):
            call_command("restore", name, even_if_changed=True)
        assert Item.objects.get().title == "The Hobbit"
        assert [path for path in sorted(data.rglob("*")) if path.name != ".running"] == before

    refused("hoardstuff-1999-01-01-000000", "There is no")
    with open(data / making.RUNNING, "w") as lock:
        restoring.fcntl.flock(lock, restoring.fcntl.LOCK_SH)
        refused(made.name, "is running")
    with closing(sqlite3.connect(made.path / "hoardstuff.db")) as file:
        file.execute("INSERT INTO django_migrations (app, name, applied) VALUES ('jobs', '9999_new', '2030-01-01')")
        file.commit()
    refused(made.name, "newer version")
    (made.path / "hoardstuff.db").write_bytes(b"SQLite format 3\0" + b"rubbish" * 500)
    refused(made.name, "damaged")
    (made.path / backups.ABOUT).unlink()
    before.remove(made.path / backups.ABOUT)
    refused(made.name, "isn't a whole")


@whole
def test_a_folder_that_cant_be_moved_puts_everything_back(book, data, monkeypatch):
    made = making.make("when asked")
    before = _files(data)
    real, moved = os.rename, []

    def rename(source, target):
        moved.append(source)
        if len(moved) == 3:
            raise PermissionError(13, "Not allowed", str(source))
        real(source, target)

    monkeypatch.setattr(os, "rename", rename)
    with pytest.raises(backups.Failed, match="Not allowed. Nothing was changed"):
        restoring.restore(made.name, keep_present=False)
    assert _files(data) == before


def test_the_command_lists_them(people, capsys):
    _pretend(timezone.now())
    call_command("restore")
    assert backups.every()[0].name in capsys.readouterr().out


def test_the_app_starts_the_command_in_a_process_of_its_own(data, monkeypatch):
    ran = []

    class Done:
        returncode = 1

    monkeypatch.setattr(schedule.subprocess, "run", lambda command, **_: ran.append(command) or Done)
    monkeypatch.setattr(
        schedule.threading, "Thread", lambda target, **_: type("T", (), {"start": staticmethod(target)})
    )
    schedule.start(asked=True)
    assert ran[0][1:] == [str(settings.BASE_DIR / "manage.py"), "backup"]
    assert "Something stopped it" in backups.state()["error"] and not schedule.under_way()
