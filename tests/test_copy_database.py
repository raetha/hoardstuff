"""Moving to another database. The new one is the tests' own, and the old one a SQLite file."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.apps import apps
from django.conf import settings
from django.core import serializers
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.db import connection, connections, transaction
from django.db.backends.base.base import BaseDatabaseWrapper

from hoardstuff import env
from hoardstuff.accounts.models import User
from hoardstuff.files import keeping
from hoardstuff.files.models import StoredFile
from hoardstuff.groups.models import Group
from hoardstuff.inventory import places
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.siteconfig import copying

pytestmark = pytest.mark.django_db(transaction=True)
THEN = datetime(2020, 5, 17, 12, 30, 15, 123456, tzinfo=UTC)


def _rows(database="default") -> dict:
    return {
        model._meta.label: list(model._base_manager.using(database).order_by("pk").values())
        for model in apps.get_models(include_auto_created=True)
    }


@pytest.fixture(autouse=True)
def _two_databases(monkeypatch, tmp_path, django_db_blocker):
    """Lets a test reach a database that isn't the tests' own, and keeps the file in a folder of its own."""
    monkeypatch.setattr(BaseDatabaseWrapper, "ensure_connection", django_db_blocker._real_ensure_connection)
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)


@pytest.fixture
def moved(tmp_path):
    """A SQLite file with a household in it, beside an empty database. Gives the rows that are in the file."""
    robin = User.objects.create_user("robin", "robin@example.org", password="a-long-secret", name="Robin")
    family = Group.objects.create(name="Family")
    family.people.create(user=robin, manager=True)
    own = CollectionType.objects.create(slug="teapots", name="Teapots", noun="teapot", created_by=robin)
    for kind in ("books", own.slug):
        shelf = Collection.objects.create(owner=robin, name=kind, type=CollectionType.objects.get(slug=kind))
        for n in range(3):
            Item.objects.create(
                collection=shelf, title=f"Thing {n} 🫖", price=Decimal("12.50"), added_by=robin,
                data={"subjects": ["Tea"], "pages": 3}, place=places.from_text("Home > Study", family),
            )  # fmt: skip
    keeping.add(Item.objects.first(), SimpleUploadedFile("a.pdf", b"%PDF-1.7"), by=robin, what="receipt")
    models = apps.get_models()
    text = serializers.serialize("json", [thing for model in models for thing in model._base_manager.all()])

    config = connections.configure_settings({"default": {}, "file": env.database("", tmp_path)})
    connections.settings["file"] = config["file"]
    call_command("migrate", database="file", interactive=False, verbosity=0)
    with transaction.atomic(using="file"):
        for model in models:
            model._base_manager.using("file").all().delete()
        for thing in serializers.deserialize("json", text, using="file"):
            thing.save(using="file")
    Item.objects.using("file").update(added_at=THEN, changed_at=THEN)
    rows = _rows("file")
    connections["file"].close()
    del connections["file"], connections.settings["file"]
    call_command("flush", interactive=False, verbosity=0)
    return rows


def test_everything_moves_as_it_was(moved, client):
    call_command("copy_database")
    after = _rows()
    assert after == moved
    assert after["inventory.Item"][0]["added_at"] == THEN
    # New things don't get a number that is taken.
    client.post("/login/", {"username": "robin", "password": "a-long-secret"})
    robin = User.objects.get()
    assert Item.objects.create(collection=Collection.objects.first(), title="New", added_by=robin).pk > 6
    assert client.get("/").status_code == 200


def test_an_empty_database_is_made_without_touching_this_one(tmp_path):
    """As a backup of PostgreSQL or MariaDB does. A migration that fills something has to say in which database."""
    robin = User.objects.create_user("robin", "robin@example.org", password="a-long-secret")
    games = Collection.objects.create(owner=robin, name="Games", type=CollectionType.objects.get(slug="board-games"))
    for title, kind in (("Catan", "Base game"), ("Catan: Seafarers", "Expansion")):
        Item.objects.create(collection=games, title=title, added_by=robin, data={"format": kind})
    before = _rows()
    with copying.known_as("beside", env.database("", tmp_path)):
        call_command("migrate", database="beside", interactive=False, verbosity=0)
    assert _rows() == before


def test_files_that_did_not_come_along_are_told(moved, capsys):
    call_command("copy_database")
    assert "1 of the files" not in capsys.readouterr().out
    keeping.remove(StoredFile.objects.get().name)
    call_command("flush", interactive=False, verbosity=0)
    call_command("copy_database")
    assert "1 of the files" in capsys.readouterr().out


def test_it_never_writes_over_a_server_in_use(moved):
    User.objects.create_user("sam", password="a-long-secret")
    with pytest.raises(CommandError, match="already has accounts"):
        call_command("copy_database")
    assert User.objects.get().username == "sam"


@pytest.mark.skipif(connection.vendor == "sqlite", reason="SQLite takes a text of any length")
def test_what_doesnt_fit_is_named_and_nothing_is_copied(moved, tmp_path):
    with closing(sqlite3.connect(tmp_path / "hoardstuff.db")) as file, file:
        file.execute("UPDATE inventory_item SET title = ? WHERE id = (SELECT max(id) FROM inventory_item)", ["x" * 400])
    with pytest.raises(CommandError, match=r"doesn't take item \d+"):
        call_command("copy_database")
    assert not User.objects.exists() and CollectionType.objects.exists()


def test_an_older_database_is_updated_first(moved, tmp_path):
    with closing(sqlite3.connect(tmp_path / "hoardstuff.db")) as file, file:
        file.execute("DELETE FROM django_migrations WHERE app = 'jobs'")
    with pytest.raises(CommandError, match="another version"):
        call_command("copy_database")


def test_wrong_addresses(tmp_path, monkeypatch):
    with pytest.raises(CommandError, match="no SQLite database"):
        call_command("copy_database")
    with pytest.raises(CommandError, match="Write the address like"):
        call_command("copy_database", "mongodb://db/hoard")
    monkeypatch.setitem(settings.DATABASES, "default", env.database("postgres://a:b@db/hoard", tmp_path))
    with pytest.raises(CommandError, match="uses now"):
        call_command("copy_database", "postgres://a:b@db/hoard")
