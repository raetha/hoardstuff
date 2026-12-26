"""What a release's migrations are made of: only what differs from the release before."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.db import connection, migrations, models
from django.db.migrations.graph import MigrationGraph
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.state import ProjectState
from django.db.migrations.writer import MigrationWriter

from hoardstuff.siteconfig import structure

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import check_migrations  # noqa: E402
import release_migrations  # noqa: E402

APP = "shed"


def _number():
    return models.BigAutoField(primary_key=True)


def _state(*operations, start=None) -> ProjectState:
    state = start.clone() if start else ProjectState()
    for one in operations:
        one.state_forwards(APP, state)
    return state


RELEASED = [
    migrations.CreateModel(
        "Tool", [("id", _number()), ("name", models.CharField(max_length=40)), ("weight", models.IntegerField())]
    ),
    migrations.CreateModel("Box", [("id", _number()), ("label", models.CharField(max_length=40))]),
]


def _fold(*steps):
    """The operations of a release after RELEASED, what is left to do by hand, and what is lost."""
    before = _state(*RELEASED)
    made = {}
    for number, operations in enumerate(steps, 2):
        step = migrations.Migration(f"{number:04}_step", APP)
        step.operations = operations
        made[APP, step.name] = step
    here = SimpleNamespace(
        ours={APP}, disk=made, steps=list(made), releases={"one": None}, loader=SimpleNamespace(graph=MigrationGraph()),
        released=lambda: before.clone(),
    )  # fmt: skip
    after = _state(*(one for some in steps for one in some), start=before)
    found, todo = release_migrations.differences(here, after)
    release = migrations.Migration("0009_release_0_2_0", APP)
    release.operations = found[APP]["operations"]
    ends = _state(*release.operations, start=before)
    assert {key: set(one.fields) for key, one in ends.models.items()} == {
        key: set(one.fields) for key, one in after.models.items()
    }
    return release, todo, release_migrations.losses(before, release)


def _kinds(release) -> list[str]:
    return [type(one).__name__ for one in release.operations]


def test_what_came_and_went_between_two_releases_never_happens():
    release, todo, lost = _fold(
        [migrations.CreateModel("Idea", [("id", _number())]), migrations.RemoveField("tool", "name")],
        [migrations.AddField("tool", "name", models.CharField(max_length=40, default=""), preserve_default=False)],
        [migrations.DeleteModel("Idea"), migrations.RenameField("box", "label", "text")],
        [migrations.RenameField("box", "text", "label")],
    )
    assert (release.operations, todo, lost) == ([], [], [])


def test_a_rename_stays_one_and_isnt_taken_for_a_new_column():
    release, _todo, lost = _fold(
        [migrations.RenameField("tool", "name", "title"), migrations.RenameModel("Box", "Crate")],
        [migrations.RenameField("tool", "title", "called"), migrations.RenameField("crate", "label", "text")],
        [migrations.AlterField("tool", "called", models.CharField(max_length=80))],
    )
    assert sorted(_kinds(release)) == ["AlterField", "RenameField", "RenameField", "RenameModel"]
    assert lost == []


def test_a_name_that_another_column_had_is_left_to_a_person():
    with pytest.raises(SystemExit, match="by hand"):
        _fold([migrations.RemoveField("tool", "name"), migrations.RenameField("tool", "weight", "name")])


def test_what_is_deleted_or_cut_off_is_told():
    _release, _todo, lost = _fold(
        [
            migrations.RemoveField("tool", "weight"),
            migrations.AlterField("tool", "name", models.CharField(max_length=10)),
            migrations.DeleteModel("Box"),
        ]
    )
    assert sorted(lost) == ["shed.box", "shed.tool.name", "shed.tool.weight"]


def heavy(apps, schema_editor):
    tools = apps.get_model(APP, "Tool").objects.using(schema_editor.connection.alias)
    for tool in tools.all():
        tool.size = "heavy" if tool.weight > 5 else "light"
        tool.save()


@pytest.mark.django_db(transaction=True)
def test_a_data_step_runs_before_what_it_reads_is_dropped():
    release, todo, lost = _fold(
        [migrations.AddField("tool", "size", models.CharField(max_length=9, null=True))],
        [migrations.RunPython(heavy), migrations.RemoveField("tool", "weight")],
        [migrations.AlterField("tool", "size", models.CharField(max_length=9))],
    )
    assert _kinds(release) == ["AddField", "RunPython", "AlterField", "RemoveField"]
    assert any("heavy" in one for one in todo) and lost == ["shed.tool.weight"]

    first = migrations.Migration("0001_release_0_1_0", APP)
    first.operations = RELEASED
    tables = [f"{APP}_tool", f"{APP}_box"]
    try:
        with connection.schema_editor() as editor:
            state = first.apply(ProjectState(), editor)
        tools = state.apps.get_model(APP, "Tool").objects
        tools.create(name="Anvil", weight=80)
        tools.create(name="Awl", weight=1)
        with connection.schema_editor() as editor:
            state = release.apply(state, editor)
        tools = state.apps.get_model(APP, "Tool").objects.order_by("name")
        assert list(tools.values_list("name", "size")) == [("Anvil", "heavy"), ("Awl", "light")]
    finally:
        with connection.cursor() as cursor:
            for table in tables:
                cursor.execute(f"DROP TABLE IF EXISTS {table}")


def test_a_release_can_be_written_down():
    release, _todo, _lost = _fold([migrations.AddField("tool", "note", models.TextField(default=""))])
    assert "AddField" in MigrationWriter(release).as_string()


def test_every_release_says_why_it_deletes_something():
    assert release_migrations.check() == []


def test_a_step_may_go_when_a_release_stands_for_it(tmp_path):
    folder = tmp_path / "hoardstuff/shed/migrations"
    folder.mkdir(parents=True)
    (folder / "0003_release_0_1_0.py").write_text(
        'class Migration:\n    replaces = [("shed", "0001_initial"), ("shed", "0002_more")]\n'
    )
    assert check_migrations.replaced(tmp_path) == {
        "hoardstuff/shed/migrations/0001_initial.py",
        "hoardstuff/shed/migrations/0002_more.py",
    }


@pytest.fixture
def released(monkeypatch):
    """Has this version come with a release's migration in the place of the steps that are given."""

    def put(*steps):
        load = MigrationLoader.load_disk

        def with_release(self):
            load(self)
            release = migrations.Migration("0099_release_9_9_9", "jobs")
            release.replaces = [("jobs", name) for name in steps]
            for step in release.replaces:
                self.disk_migrations.pop(step, None)
            self.disk_migrations["jobs", release.name] = release

        monkeypatch.setattr(MigrationLoader, "load_disk", with_release)

    return put


@pytest.mark.django_db
def test_a_database_with_every_step_goes_on_as_the_release(released):
    released("0001_initial")
    structure.refuse_halfway()
    assert structure.unknown_steps() == []


@pytest.mark.django_db
def test_a_database_with_only_some_steps_is_refused(released):
    released("0001_initial", "0002_later")
    with pytest.raises(structure.Halfway, match=r"9\.9\.9"):
        structure.bring_up_to_date()
