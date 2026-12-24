"""The check of the database, and what it puts right."""

import sys
from pathlib import Path

import pytest
from django.db import connection
from django.urls import reverse

from hoardstuff.backups import making
from hoardstuff.inventory import builtin_types
from hoardstuff.inventory.models import CollectionType, Item, PersonalType
from hoardstuff.siteconfig import structure

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import check_migrations  # noqa: E402

changes_tables = pytest.mark.django_db(transaction=True)


@pytest.fixture
def run(monkeypatch):
    """Runs SQL behind Django's back, and leaves the tables whole for the next test."""
    monkeypatch.setattr(making, "before_an_update", lambda **_: None)

    def run(*lines):
        with connection.cursor() as cursor:
            for line in lines:
                cursor.execute(line)

    yield run
    assert structure.repair() == []


def _said(found) -> str:
    return " ".join(str(one.what) for one in found)


@pytest.mark.django_db
def test_a_database_that_is_up_to_date_has_nothing_wrong():
    assert structure.check() == [] and structure.unknown_steps() == []


@changes_tables
def test_what_is_missing_is_added_and_nothing_is_lost(book, run):
    run(
        "DROP TABLE jobs_job",
        "ALTER TABLE inventory_item DROP COLUMN private_text",
        "ALTER TABLE inventory_item DROP COLUMN gone_to",
        "ALTER TABLE inventory_item DROP COLUMN gone_for",
    )
    found = structure.check()
    for name in ("jobs_job", "private_text", "gone_to", "gone_for"):
        assert name in _said(found)
    assert all(one.fix for one in found)
    assert structure.repair() == []
    kept = Item.objects.get()
    assert (kept.title, kept.data["pages"], kept.private_text, kept.gone_to, kept.gone_for) == (
        "The Hobbit", 310, "", "", None,
    )  # fmt: skip


@changes_tables
def test_an_index_and_a_rule_are_put_back(shelf, run):
    model, rule = PersonalType, PersonalType._meta.constraints[0]
    index = next(one for one in Item._meta.indexes if one.fields == ["collection", "work_key"])
    with connection.schema_editor() as editor:
        editor.remove_index(Item, index)
    if connection.vendor == "sqlite":  # it copies the table by the model, which has the rule
        run("DROP TABLE inventory_personaltype")
    else:
        with connection.schema_editor() as editor:
            if connection.vendor == "mysql":  # its foreign key needs an index
                editor.execute("CREATE INDEX for_the_user ON inventory_personaltype (user_id)")
            editor.remove_constraint(model, rule)
    assert "collection_id, work_key" in _said(structure.check())
    assert structure.repair() == []
    with connection.cursor() as cursor:
        assert rule.name in connection.introspection.get_constraints(cursor, model._meta.db_table)


@changes_tables
def test_a_column_it_doesnt_know_is_told_and_left_alone(book, run):
    run("ALTER TABLE inventory_item ADD COLUMN shoe_size integer", "UPDATE inventory_item SET shoe_size = 42")
    run("ALTER TABLE inventory_item DROP COLUMN gone_to")
    left = structure.repair()
    assert "shoe_size" in _said(left) and "gone_to" not in _said(left) and not any(one.fix for one in left)
    with connection.cursor() as cursor:
        cursor.execute("SELECT shoe_size FROM inventory_item")
        assert cursor.fetchone()[0] == 42
    run("ALTER TABLE inventory_item DROP COLUMN shoe_size")


@changes_tables
def test_an_older_database_is_checked_as_it_was_and_then_updated(book, run):
    """Before the last step ran, what it adds isn't missing."""
    run("DROP TABLE jobs_job", "DELETE FROM django_migrations WHERE app = 'jobs'")
    assert structure.check() == []
    run("ALTER TABLE inventory_item DROP COLUMN gone_to")
    assert structure.bring_up_to_date() == []
    assert Item.objects.get().gone_to == ""


@changes_tables
def test_steps_of_another_build_are_told(run):
    run("INSERT INTO django_migrations (app, name, applied) VALUES ('jobs', '0099_later', '2030-01-01')")
    assert structure.unknown_steps() == ["jobs.0099_later"]
    run("DELETE FROM django_migrations WHERE name = '0099_later'")


@pytest.mark.django_db
def test_the_built_in_types_are_put_right_without_taking_someones_own(people):
    CollectionType.objects.filter(slug="stamps").delete()
    CollectionType.objects.filter(slug="lego").delete()
    CollectionType.objects.filter(slug="coins").update(noun="cent")
    own = CollectionType.objects.create(
        slug="lego", name="My bricks", noun="set", created_by=people["robin"], fields=[{"key": "my-box"}]
    )
    assert builtin_types.outdated("default")
    builtin_types.save("default")
    assert not builtin_types.outdated("default")
    assert CollectionType.objects.get(slug="lego").builtin and CollectionType.objects.get(slug="coins").noun == "coin"
    own.refresh_from_db()
    assert (own.slug, own.name, own.builtin, own.fields) == ("lego-2", "My bricks", False, [{"key": "my-box"}])


@changes_tables
def test_who_runs_the_server_can_check_and_repair(client, people, run):
    client.force_login(people["robin"])
    assert client.get(reverse("database")).status_code in (302, 403, 404)
    client.force_login(people["alex"])
    assert "All is well" in client.get(reverse("database")).text
    CollectionType.objects.filter(slug="stamps").delete()
    run("DROP TABLE jobs_job")
    page = client.get(reverse("database")).text
    assert "The table jobs_job is missing." in page and "Can be repaired" in page
    page = client.post(reverse("database"), follow=True).text
    assert "Repaired." in page and "All is well" in page
    assert CollectionType.objects.filter(slug="stamps").exists()


def test_types_that_came_with_an_update_are_offered(client, shelf, people):
    """Robin collects books only, and never said anything about the rest but stamps."""
    client.force_login(people["robin"])
    stamps = CollectionType.objects.get(slug="stamps")
    PersonalType.objects.create(user=people["robin"], type=stamps, on=False)
    page = client.get(reverse("collection_new")).text
    assert "More you can collect" in page and "?type=lego" in page
    assert "?type=stamps" not in page and "?type=books" not in page


def test_each_app_names_its_newest_migration():
    assert check_migrations.not_named() == []


def test_a_migration_nobody_named_is_found(tmp_path):
    folder = tmp_path / "hoardstuff/jobs/migrations"
    folder.mkdir(parents=True)
    for name in ("0001_initial", "0002_one", "0002_other"):
        (folder / f"{name}.py").touch()
    (folder / "latest.txt").write_text("0001_initial\n")
    assert check_migrations.not_named(tmp_path) == [
        "hoardstuff/jobs/migrations/latest.txt has to say 0002_other",
        "hoardstuff/jobs/migrations has 0002 twice",
    ]
