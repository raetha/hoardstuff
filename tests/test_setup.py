"""The steps on a new server. Making a database is tried on the server the tests use, when that isn't SQLite."""

import json
import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing

import psycopg
import pymysql
import pytest
from django.conf import settings
from django.db import connection
from django.db.backends.base.base import BaseDatabaseWrapper
from django.urls import reverse

from hoardstuff import env, extras, kept, packages, siteconfig
from hoardstuff.accounts import access
from hoardstuff.accounts.models import User
from hoardstuff.inventory import builtin_types
from hoardstuff.inventory.models import CollectionType
from hoardstuff.market import beginning, catalog
from hoardstuff.packages import installed
from hoardstuff.setup import databases
from hoardstuff.siteconfig.models import Setting

ACCOUNT = {"name": "Alex", "username": "Alex", "password": "a-long-secret", "address": "Alex@Example.org"}
STEPS = ("setup_database", "setup_server", "setup_packages", "setup_along", "setup_account")


@pytest.fixture(autouse=True)
def _new_server(monkeypatch, tmp_path):
    """One with nothing said about its database, and that doesn't start again."""
    monkeypatch.delenv("HOARDSTUFF_DATABASE_URL", raising=False)
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    monkeypatch.setattr(settings, "DATABASE_ADDRESS", "")
    monkeypatch.setattr(databases, "_start_again", lambda: None)


@pytest.fixture
def inside(client, db):
    """Someone who gave the code."""
    assert client.post(reverse("setup"), {"code": access.setup_code()}).url == reverse("setup_database")
    return client


# ---- who may


@pytest.mark.django_db
def test_every_step_needs_the_code_from_the_log(client, caplog):
    for name in STEPS:
        assert client.get(reverse(name)).url == reverse("setup")
        assert client.post(reverse(name), {**ACCOUNT, "site_name": "Mine now", "kind": ""}).url == reverse("setup")
    other = reverse("setup_other_database", args=["postgres"])
    assert client.get(other).url == client.post(other, {"way": "have"}).url == reverse("setup")
    assert not User.objects.exists() and not siteconfig.saved()
    assert client.get("/", follow=True).status_code == 200
    assert access.setup_code() in caplog.text


@pytest.mark.django_db
@pytest.mark.parametrize("code", ["", "abcd-efgh-jkmn", "é"])
def test_a_wrong_code_opens_nothing(client, code):
    page = client.post(reverse("setup"), {"code": code})
    assert page.status_code == 200 and access.setup_code() not in page.text
    client.cookies["setup"] = "open"
    assert client.get(reverse("setup_account")).url == reverse("setup")


def test_nothing_is_left_open_once_there_is_an_account(inside, people):
    for name in ("setup", *STEPS):
        assert inside.post(reverse(name), {**ACCOUNT, "username": "mallory", "kind": ""}).url == "/"
    assert not User.objects.filter(username="mallory").exists()


# ---- the way through


def test_from_the_code_to_the_first_account(inside):
    assert "Step 1 of 5" in inside.get(reverse("setup_database")).text
    assert inside.post(reverse("setup_database"), {"kind": ""}).url == reverse("setup_server")
    page = inside.get(reverse("setup_server")).text
    assert 'data-guess="language time_zone hours"' in page and '<optgroup label="Europe">' in page
    given = {
        "site_name": "Attic",
        "language": "en",
        "time_zone": "Asia/Tokyo",
        "hours": "12",
        "currency": "¥",
        "currency_code": "",
    }
    assert inside.post(reverse("setup_server"), given).url == reverse("setup_packages")
    assert siteconfig.values().items() >= given.items()
    assert "data-guess" not in inside.get(reverse("setup_server")).text
    assert inside.post(reverse("setup_account"), ACCOUNT).url == reverse("setup_ready")
    user = User.objects.get()
    assert user.is_staff and user.username == "alex"
    assert inside.get(reverse("setup_ready")).status_code == 200
    assert not inside.cookies["setup"].value


def test_password_managers_are_asked_only_about_the_first_account(client, inside):
    steps = [client.get(reverse(name)).text for name in ("setup_database", "setup_server")]
    steps.append(client.get(reverse("setup_other_database", args=["postgres"])).text)
    for box in re.findall(r"<input[^>]*>", "".join(steps)):
        assert "data-1p-ignore" in box or re.search(r'type="(hidden|radio|checkbox|number)"', box), box
    assert "data-1p-ignore" not in client.get(reverse("setup_account")).text


def test_weak_first_password_is_refused(inside):
    assert "too short" in inside.post(reverse("setup_account"), {**ACCOUNT, "password": "short"}).text
    assert not User.objects.exists()


def test_a_database_set_in_the_container_is_not_asked_about(inside, monkeypatch):
    monkeypatch.setenv("HOARDSTUFF_DATABASE_URL", "postgres://a:b@db/hoard")
    monkeypatch.setattr(settings, "DATABASE_ADDRESS", "postgres://a:b@db/hoard")
    assert inside.get(reverse("setup_database")).url == reverse("setup_server")
    assert inside.get(reverse("setup_other_database", args=["postgres"])).status_code == 404
    assert "Step 1 of 4" in inside.get(reverse("setup_server")).text


# ---- the choice


def test_the_choice_is_a_private_file_that_the_container_can_overrule(tmp_path, monkeypatch):
    assert env.database_address(tmp_path) == ""
    (tmp_path / "database_url").write_text("postgres://a:b@db/hoard\n")
    assert env.database_address(tmp_path) == "postgres://a:b@db/hoard"
    monkeypatch.setenv("HOARDSTUFF_DATABASE_URL", "mariadb://a:b@db/hoard")
    assert env.database_address(tmp_path) == "mariadb://a:b@db/hoard"


@pytest.mark.django_db
def test_no_account_is_made_while_the_database_changes(client, tmp_path):
    (tmp_path / "database_url").write_text("postgres://a:b@db/hoard")
    page = client.post(reverse("setup_account"), ACCOUNT)
    assert "Changing to the database" in page.text and 'http-equiv="refresh"' in page.text
    assert not User.objects.exists()


def test_the_main_process_never_loads_the_settings():
    """Or the workers it starts after the choice would still use the old database."""
    look = "import sys, hoardstuff.worker; print([name for name in sys.modules if name == 'hoardstuff.settings'])"
    done = subprocess.run(
        [sys.executable, "-c", look],
        capture_output=True,
        text=True,
        env={**os.environ, "DJANGO_SETTINGS_MODULE": "hoardstuff.settings"},
        cwd=settings.BASE_DIR,
    )
    assert done.stdout.strip() == "[]", done.stderr


@pytest.mark.parametrize(
    ("host", "user", "password", "address"),
    [
        ("db", "hoard", "p@s/s", "postgres://hoard:p%40s%2Fs@db:5432/hoard"),
        ("fd00::5", "a b", "", "postgres://a%20b:@[fd00::5]:5432/hoard"),
    ],
)
def test_addresses_come_back_as_they_were(tmp_path, host, user, password, address):
    assert databases.Server(databases.KINDS["postgres"], host, 5432).address("hoard", user, password) == address
    made = env.database(address, tmp_path)
    assert (made["HOST"], made["USER"], made["PASSWORD"], made["NAME"]) == (host, user, password, "hoard")


@pytest.mark.parametrize("kind", databases.KINDS)
def test_a_server_that_does_not_answer(inside, tmp_path, kind, caplog):
    # Nothing listens on port 1.
    given = {"way": "make", "host": "localhost", "port": 1, "admin": "root", "admin_password": "hunter2", "name": "h"}
    page = inside.post(reverse("setup_other_database", args=[kind]), given).text
    assert "localhost is that container itself" in page and "hunter2" not in page
    assert not (tmp_path / "database_url").exists()
    assert "at localhost port 1 can't be used" in caplog.text and "hunter2" not in caplog.text


@pytest.mark.parametrize(
    ("kind", "error"),
    [
        ("postgres", psycopg.OperationalError('connection failed: FATAL:  password authentication failed for "root"')),
        ("postgres", psycopg.errors.InsufficientPrivilege("permission denied to create role")),
        ("mariadb", pymysql.err.OperationalError(1045, "Access denied for user 'root'@'localhost'")),
    ],
)
def test_a_server_that_says_no_was_the_right_one(kind, error):
    said = databases.Server(databases.KINDS[kind], "localhost", 1).why(error)
    assert "container" not in said and ("denied" in said or "failed" in said)


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"host": "db/x?y"}, "Only a name or an address"),
        ({"name": "x`; DROP"}, "Small letters, digits"),
        ({"port": "70000"}, "65535"),
    ],
)
def test_what_cannot_be_right_is_refused(inside, change, says, monkeypatch):
    monkeypatch.setattr(databases, "make", lambda *_: pytest.fail("it was tried"))
    given = {"way": "make", "host": "db", "port": 5432, "admin": "root", "admin_password": "x", "name": "hoard"}
    assert says in inside.post(reverse("setup_other_database", args=["postgres"]), {**given, **change}).text


@pytest.mark.django_db(transaction=True)
class TestAnother:
    """These reach a database that isn't the tests' own."""

    @pytest.fixture(autouse=True)
    def _reach(self, monkeypatch, django_db_blocker):
        monkeypatch.setattr(BaseDatabaseWrapper, "ensure_connection", django_db_blocker._real_ensure_connection)

    @pytest.fixture
    def server(self):
        """The one the tests use, with a way to ask it something, and without what a test made there."""
        if connection.vendor == "sqlite":
            pytest.skip("SQLite has no server")
        now = connection.settings_dict
        kind = databases.KINDS["postgres" if connection.vendor == "postgresql" else "mariadb"]
        there = databases.Server(kind, now["HOST"], int(now["PORT"] or kind.port))
        there_as = {"host": there.host, "port": there.port, "user": now["USER"], "password": now["PASSWORD"]}
        if kind.key == "postgres":
            talk = psycopg.connect(**there_as, dbname="postgres", autocommit=True)
        else:
            talk = pymysql.connect(**there_as, autocommit=True)

        def ask(words):
            with talk.cursor() as cursor:
                cursor.execute(words)
                return cursor.fetchall() if cursor.description else None

        yield there, there_as, ask
        for name in ("hoardstuff", "hoard_new"):
            ask(f"DROP DATABASE IF EXISTS {name}")
            ask(f"DROP ROLE IF EXISTS {name}" if kind.key == "postgres" else f"DROP USER IF EXISTS {name}")
        talk.close()

    def _page(self, server):
        return reverse("setup_other_database", args=[server.kind.key])

    def _make(self, inside, server, there_as, **change):
        given = {"way": "make", "host": server.host, "port": server.port, "admin": there_as["user"]}
        given |= {"admin_password": there_as["password"], "name": "hoard_new", **change}
        return inside.post(self._page(server), given)

    def test_it_is_made_with_a_user_of_its_own(self, inside, server, tmp_path):
        there, there_as, ask = server
        siteconfig.save("site_name", "Attic")
        assert self._make(inside, there, there_as).url == reverse("setup_server")
        path = tmp_path / "database_url"
        assert path.stat().st_mode & 0o077 == 0
        made = env.database(path.read_text(), tmp_path)
        assert made["USER"] == made["NAME"] == "hoard_new" and made["PASSWORD"] != there_as["password"]
        with databases.known_as("look", made) as new, new.cursor() as cursor:
            cursor.execute("SELECT value FROM siteconfig_setting WHERE siteconfig_setting.key = 'site_name'")
            assert cursor.fetchone() == ("Attic",)
            cursor.execute("SELECT count(*) FROM inventory_collectiontype")
            assert cursor.fetchone()[0] > 3
        # Again, with a name that is taken: what is there stays
        path.unlink()
        assert "Pick another name" in self._make(inside, there, there_as).text
        with databases.known_as("look", made) as new:
            assert "accounts_user" in new.introspection.table_names()

    def test_nothing_is_left_when_it_fails(self, inside, server, tmp_path, monkeypatch):
        there, there_as, ask = server
        choose = databases.choose

        def fail(*args, **more):
            raise databases.Failed("The disk is full")

        monkeypatch.setattr(databases, "choose", fail)
        assert "The disk is full" in self._make(inside, there, there_as).text
        assert not (tmp_path / "database_url").exists()
        monkeypatch.setattr(databases, "choose", choose)
        assert self._make(inside, there, there_as).status_code == 302

    def test_the_instructions_work(self, inside, server, tmp_path):
        there, there_as, ask = server
        page = inside.get(self._page(there)).text
        words = re.search(r'<pre class="sql"[^>]*>(.+?)</pre>', page, re.DOTALL)[1]
        password = re.search(r'name="password" value="([^"]+)"', page)[1]
        assert password in words
        for line in words.replace("&#x27;", "'").split(";"):
            if line.strip():
                ask(line)
        given = {"way": "have", "host": there.host, "port": there.port, "name": "hoardstuff", "user": "hoardstuff"}
        assert inside.post(self._page(there), {**given, "password": password}).url == reverse("setup_server")
        address = (tmp_path / "database_url").read_text()

        # On a later new server, that one has accounts.
        (tmp_path / "database_url").unlink()
        with databases.known_as("look", env.database(address, tmp_path)):
            User.objects.using("look").create(username="robin", name="Robin")
        page = inside.post(self._page(there), {**given, "password": password}).text
        assert "accounts in that database already" in page and "Use it as it is" in page
        assert not (tmp_path / "database_url").exists()
        answer = inside.post(self._page(there), {**given, "password": password, "with_accounts": "on"})
        assert answer.status_code == 302 and (tmp_path / "database_url").read_text() == address

    def test_something_elses_database_is_left_alone(self, inside, server, tmp_path):
        there, there_as, ask = server
        ask("CREATE DATABASE hoard_new")
        address = there.address("hoard_new", there_as["user"], there_as["password"])
        with databases.known_as("look", env.database(address, tmp_path)) as new, new.cursor() as cursor:
            cursor.execute("CREATE TABLE wiki_page (title integer)")
        given = {"way": "have", "host": there.host, "port": there.port, "name": "hoard_new"}
        given |= {"user": there_as["user"], "password": there_as["password"]}
        assert "something else in that database" in inside.post(self._page(there), given).text
        with databases.known_as("look", env.database(address, tmp_path)) as new:
            assert new.introspection.table_names() == ["wiki_page"]

    def test_back_to_the_built_in_one(self, inside, tmp_path, monkeypatch):
        (tmp_path / "database_url").write_text("postgres://a:b@db/hoard")
        monkeypatch.setattr(settings, "DATABASE_ADDRESS", "postgres://a:b@db/hoard")
        assert "in use" in inside.get(reverse("setup_database")).text
        assert inside.post(reverse("setup_database"), {"kind": "postgres"}).url == reverse("setup_server")
        assert inside.post(reverse("setup_database"), {"kind": "postgres", "another": ""}).url.endswith("/postgres/")
        assert inside.post(reverse("setup_database"), {"kind": ""}).url == reverse("setup_server")
        assert not (tmp_path / "database_url").exists() and (tmp_path / "hoardstuff.db").exists()

    def test_a_newer_one_is_refused(self, tmp_path, monkeypatch):
        (tmp_path / "database_url").write_text("postgres://a:b@db/hoard")
        databases.choose("")
        with closing(sqlite3.connect(tmp_path / "hoardstuff.db")) as file, file:
            file.execute(
                "INSERT INTO django_migrations (app, name, applied) VALUES ('jobs', '0099_later', '2030-01-01')"
            )
        (tmp_path / "database_url").write_text("postgres://a:b@db/hoard")
        with pytest.raises(databases.Failed, match="newer version"):
            databases.choose("")


@pytest.fixture
def first_start(inside, tmp_path, monkeypatch):
    """What docker/entrypoint.py does on a new server."""
    monkeypatch.setattr(installed, "data", lambda: tmp_path)
    beginning.settle()
    monkeypatch.setattr(packages, "USED", installed.word())


def _offered() -> set[str]:
    return {*CollectionType.objects.filter(offered=True).values_list("slug", flat=True)}


def _ticked(page: str) -> set[str]:
    """What goes along with the form as it is, in a ticked box or a hidden one."""
    return {
        re.search(r'value="([^"]+)"', box)[1]
        for box in re.findall(r'<input[^>]* name="ticked"[^>]*>', page)
        if "hidden" in box or " checked" in box
    }


def test_nothing_is_ticked_and_going_on_leaves_everything_off(inside, first_start):
    page = inside.get(reverse("setup_packages")).text
    assert " checked" not in page
    for key in ("books", "magic", "loans", "round-years", "harbour"):
        assert f'value="{key}"' in page
    assert 'value="tmdb"' not in page  # it goes with films, so the next step has it
    to = inside.post(reverse("setup_packages")).url
    page = inside.get(to).text
    assert 'value="upcitemdb"' in page and " checked" not in page and 'value="tmdb"' not in page
    assert inside.post(to).url == reverse("setup_account")
    assert not _offered() and installed.choices()["on"] == [] and not packages.changing()
    assert not any(extras.is_on(key) for key in extras.APPS)


def test_what_people_here_collect(inside, first_start):
    to = inside.post(reverse("setup_packages"), {"ticked": ["books", "magic", "loans", "nothing-we-know"]}).url
    assert not _offered()  # the next step saves it
    page = inside.get(to).text
    assert {"books", "card-games", "magic", "loans", "open-library", "scryfall", "decks"} <= _ticked(page)
    assert "nothing-we-know" not in page and 'value="tmdb"' not in page
    back = inside.get(re.search(r'href="([^"]+\?back[^"]+)"', page)[1].replace("&amp;", "&")).text
    assert _ticked(back) == {"books", "card-games", "magic", "loans"}
    chosen = _ticked(page) - {"decks"}
    assert inside.post(to, {"ticked": sorted(chosen)}).url == reverse("setup_account")
    assert _offered() == {"books", "card-games"}
    assert {*installed.choices()["on"]} == chosen - {"books", "card-games", "loans"}
    assert extras.is_on("loans") and not extras.is_on("lists")
    # Whoever goes back finds what they left out still left out.
    page = inside.get(inside.post(reverse("setup_packages"), {"ticked": ["books", "magic", "comics"]}).url).text
    assert "decks" not in _ticked(page) and "metron" in _ticked(page)


def test_a_server_without_types_is_ready_for_ones_own(inside, first_start):
    inside.post(reverse("setup_account"), ACCOUNT)
    home = inside.get("/").text
    assert "Start your first collection" in home and "Types in the marketplace" in home
    page = inside.get(reverse("collection_new")).text
    assert "Make a type of your own" in page and "Start it" not in page
    made = {"name": "Fountain pens", "noun": "pen", "shape": "box", "lookup": "none"}
    form = inside.get(reverse("type_new")).context["form"]
    sent = {name: form[name].value() or "" for name in form.fields} | made
    to = inside.post(f"{reverse('type_new')}?start=1", sent).url
    assert to == reverse("collection_new", query={"type": "fountain-pens"})
    page = inside.get(to).text
    assert "Start it" in page and "checked" in page


# ---- servers that were there before, and backups of them


@pytest.fixture
def before(people, tmp_path, monkeypatch):
    monkeypatch.setattr(installed, "data", lambda: tmp_path)
    return tmp_path


@pytest.mark.parametrize("said", [None, {"off": ["decks"], "on": ["about-makers"], "held": {"tmdb": "1.0.0"}}])
def test_a_server_that_people_use_keeps_what_it_has(before, said):
    CollectionType.objects.filter(slug="stamps").update(offered=False)
    siteconfig.save("lists", "")
    if said:
        installed.write(before / "packages/choices.json", json.dumps(said))
    beginning.settle()
    now = installed.choices()
    assert now["decided"] and {*now["on"]} == (
        packages.usual().keys() - {"decks"} | {"about-makers"} if said else packages.usual().keys()
    )
    assert now["held"] == ({"tmdb": "1.0.0"} if said else {})
    assert "stamps" not in _offered() and "books" in _offered()
    assert extras.is_on("loans") and not extras.is_on("lists")
    word = installed.word()
    beginning.settle()
    assert installed.word() == word


def test_a_later_start_changes_nothing(inside, first_start):
    catalog.choose({"books", "open-library", "loans"})
    beginning.settle()
    assert _offered() == {"books"} and installed.choices()["on"] == ["open-library"] and extras.is_on("loans")


def test_another_database_before_the_setup_starts_empty_too(inside, first_start):
    """Such as one that the container's configuration names since."""
    Setting.objects.all().delete()
    kept.clear()
    beginning.settle()
    assert not any(extras.is_on(key) for key in extras.APPS)


def test_a_type_that_an_update_brings_is_off(inside, first_start):
    CollectionType.objects.filter(slug__in=["furniture", "stamps"]).delete()
    installed.choose(on={"stamps": True})  # as for one that someone gets from the marketplace
    builtin_types.save("default")
    assert _offered() == {"stamps"}
