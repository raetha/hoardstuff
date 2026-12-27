#!/usr/bin/env python3
"""Rehearses the database side of a release: scripts/test_release.py

Makes the release's migrations as they would be now (`release_migrations.py`), or takes them when they are here, and
checks on databases with sample collections that

- a new one gets the same tables, columns, keys and indexes from them as from the steps on dev,
- one of the last release, and one of the first, comes out the same too, with every row and value that isn't said
  to be deleted,
- one of the newest test build is left as it is, and one of an older test build is refused and left alone,
- nothing logs a warning or an error on the way, and starting again finds nothing left to do.

Until there is a release, an old build stands in for one, beside the real first one.

Uses HOARDSTUFF_DATABASE_URL, whose tables are all dropped again and again, or else SQLite. So the database has to be
empty when it starts."""

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
# Plays the last release until there is one (pull request 146). It has the tables that decks and coin books had, so that
# moving those out is rehearsed too.
STAND_IN = "1cc79660f1da470e796bb18a92765c0a6018172f"
# What the rehearsal does on top between the two releases. None of it may reach a database of the first.
AND_BACK = """
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("inventory", "%s")]
    operations = [
        migrations.CreateModel("Passing", [("id", models.BigAutoField(primary_key=True))]),
        migrations.RenameField("item", "notes", "remarks"),
        migrations.RenameField("item", "remarks", "notes"),
        migrations.RemoveField("item", "title"),
        migrations.AddField("item", "title", models.CharField(max_length=300, default="")),
        migrations.AlterField("item", "title", models.CharField(max_length=300)),
        migrations.DeleteModel("Passing"),
    ]
"""

sys.path.insert(0, str(SCRIPTS))

import release_migrations  # noqa: E402

# ---- inside one copy of HoardStuff, on the database


def wipe() -> None:
    """Drops every table. Only called after `main` saw that the database was empty to begin with."""
    from django.db import connection

    with connection.cursor() as cursor:
        names = connection.introspection.table_names(cursor)
        if connection.vendor == "mysql":
            cursor.execute("SET foreign_key_checks = 0")
        for name in names:
            more = " CASCADE" if connection.vendor == "postgresql" else ""
            cursor.execute(f"DROP TABLE {connection.ops.quote_name(name)}{more}")


def _shape() -> dict:
    """What there is, without the names that Django makes up and without the order of columns."""
    from django.db import connection

    look, shape = connection.introspection, {}
    with connection.cursor() as cursor:
        for table in sorted(look.table_names(cursor)):
            columns = {
                one.name: [str(one.type_code), one.internal_size, one.display_size, one.null_ok, str(one.default)]
                for one in look.get_table_description(cursor, table)
            }
            rules, there = Counter(), list(look.get_constraints(cursor, table).values())
            for one in there:
                if connection.vendor == "mysql" and _spare(one, there):
                    continue
                kinds = [kind for kind in ("primary_key", "unique", "index", "check") if one[kind]]
                rules[json.dumps([one["columns"], one["foreign_key"], one.get("orders"), kinds])] += 1
            shape[table] = {"columns": columns, "rules": rules}
    return shape


def _spare(one: dict, there: list[dict]) -> bool:
    """MariaDB makes an index for each key, and drops it when another one that will do is made later, but not when
    that was there first."""
    columns = one["columns"]
    alone = one["index"] and not (one["unique"] or one["primary_key"] or one["foreign_key"])
    return alone and any(
        other["index"] and other is not one and len(other["columns"]) > len(columns)
        and other["columns"][: len(columns)] == columns for other in there
    )  # fmt: skip


def _plain(value) -> str:
    """Nothing is the same as an empty text."""
    return "" if value is None else str(value)


def _content() -> dict:
    """Every row of every table by its key."""
    from django.db import connection

    found = {}
    with connection.cursor() as cursor:
        for table in connection.introspection.table_names(cursor):
            if table.startswith("django_") or table == "auth_permission":  # Django's own bookkeeping
                continue
            key = connection.introspection.get_primary_key_column(cursor, table)
            cursor.execute(f"SELECT * FROM {connection.ops.quote_name(table)}")
            columns = [one[0] for one in cursor.description]
            rows = [dict(zip(columns, map(_plain, row), strict=True)) for row in cursor.fetchall()]
            if table == "inventory_collectiontype":  # every version saves the built-in ones again
                rows = [row for row in rows if row["builtin"] not in ("1", "True")]
            found[table] = {row[key]: row for row in rows}
    return found


def _goes(executor, plan: list) -> tuple[dict, dict]:
    """Where a plan's renames take each table and column, and what each was called in the models."""
    from django.db import migrations

    ran = [key for key in executor.loader.applied_migrations if key in executor.loader.graph.nodes]
    state = executor.loader.project_state(ran)
    goes, labels, first = {}, {}, {}
    for model in state.apps.get_models(include_auto_created=True):
        meta = model._meta
        first[meta.app_label, meta.model_name] = meta.db_table
        labels[meta.db_table] = f"{meta.app_label}.{meta.model_name}"
        for field in meta.local_concrete_fields:
            goes[meta.db_table, field.column] = field.column
            labels[meta.db_table, field.column] = f"{labels[meta.db_table]}.{field.name}"

    def column(app: str, model: str, field: str) -> str:
        return state.apps.get_model(app, model)._meta.get_field(field).column

    for step, _back in plan:
        app = step.app_label
        for one in step.operations:
            table = old = None
            if isinstance(one, migrations.RenameField):
                table, old = first.get((app, one.model_name_lower)), column(app, one.model_name, one.old_name)
            elif isinstance(one, migrations.RenameModel) and (app, one.old_name_lower) in first:
                first[app, one.new_name_lower] = first.pop((app, one.old_name_lower))
            elif isinstance(one, migrations.DeleteModel):
                first.pop((app, one.name_lower), None)
            one.state_forwards(app, state)
            if table:
                was = next((key for key, now in goes.items() if key[0] == table and now == old), None)
                if was:
                    goes[was] = column(app, one.model_name, one.new_name)
    for (app, model), table in first.items():
        if (app, model) in state.models:
            goes[table] = state.apps.get_model(app, model)._meta.db_table
    return goes, labels


def _compare(before: dict, after: dict, goes: dict, labels: dict) -> tuple[Counter, Counter]:
    """How much of what was there is gone, and how much has another value."""
    lost, changed = Counter(), Counter()
    for table, rows in before.items():
        now, name = after.get(goes.get(table, table), {}), labels.get(table, table)
        lost[name] += len(rows.keys() - now.keys())
        for key in rows.keys() & now.keys():
            for column, value in rows[key].items():
                new = now[key].get(goes.get((table, column), column), "")
                if value != new:
                    (changed if new else lost)[labels.get((table, column), f"{name}.{column}")] += 1
    return +lost, changed


def upgrade(strict: str) -> None:
    """Does what HoardStuff does when it starts, and looks at what comes out."""
    from django.apps import apps
    from django.db import connection, migrations
    from django.db.migrations.executor import MigrationExecutor

    from hoardstuff.siteconfig import structure

    said = []

    class Listener(logging.Handler):
        def emit(self, record):
            said.append(f"{record.levelname} {record.name}: {record.getMessage()}")

    logging.captureWarnings(True)
    listener = Listener(logging.WARNING)
    for name in ("", "django", "hoardstuff"):
        logging.getLogger(name).addHandler(listener)

    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    goes, labels = _goes(executor, plan)
    before = _content()
    if not before["inventory_item"]:
        sys.exit("There is nothing in the database to lose.")
    wrong = [f"In the database: {one.what}" for one in structure.bring_up_to_date()]
    connection.check_constraints()
    wrong += [f"{one} isn't known" for one in structure.unknown_steps()]
    executor = MigrationExecutor(connection)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()):
        wrong.append("Starting again would change the database once more")
    for model in apps.get_models():  # every column can be read
        list(model._base_manager.all()[:50])

    lost, changed = _compare(before, _content(), goes, labels)
    meant = {name for step, _back in plan for name in getattr(step, "deletes", {})}
    for name, many in sorted(lost.items()):
        if strict == "strict" and name not in meant:
            wrong.append(f"{name}: {many} gone, and no `deletes` says why")
        else:
            print(f"    {name}: {many} gone")
    for name, many in sorted(changed.items()):
        print(f"    {name}: {many} changed")
    if changed and not any(isinstance(one, migrations.RunPython) for step, _back in plan for one in step.operations):
        wrong.append("Values changed, and there is no data step that would")
    if wrong := [*wrong, *dict.fromkeys(said)]:
        sys.exit("\n".join(f"- {one}" for one in wrong))


def stop_halfway() -> None:
    """Leaves a new database as an older test build would: without the last step of the app that has the most."""
    from django.core.management import call_command

    here = release_migrations.Here()
    counts = Counter(app for app, _name in here.steps)
    app = max(counts, key=counts.get)
    names = [name for owner, name in here.steps if owner == app]
    call_command("migrate", app, names[-2] if len(names) > 1 else (here.last.get(app, (app, "zero"))[1]), verbosity=0)


def refused() -> None:
    from django.db import connection
    from django.db.migrations.recorder import MigrationRecorder

    from hoardstuff.siteconfig import structure

    def there():
        return _shape(), set(MigrationRecorder(connection).applied_migrations())

    before = there()
    releases = release_migrations.Here().releases.values()
    if not any(0 < len(before[1] & set(one.replaces)) < len(one.replaces) for one in releases):
        print("    No app has more than one step, so no database is halfway.")
        return
    try:
        structure.bring_up_to_date()
    except structure.Halfway as error:
        print(f"    {error}")
        if there() != before:
            sys.exit("- It was changed all the same")
    else:
        sys.exit("- It wasn't refused")


def inside(what: str, *args: str) -> None:
    sys.path.insert(0, os.getcwd())
    os.environ["DJANGO_SETTINGS_MODULE"] = "hoardstuff.settings"
    import django

    django.setup()
    from django.db import connection

    if what == "is_empty":
        with connection.cursor() as cursor:
            sys.exit(bool(connection.introspection.table_names(cursor)))
    if what == "shape":
        Path(args[0]).write_text(json.dumps(_shape()))
        return
    {"wipe": wipe, "upgrade": upgrade, "stop_halfway": stop_halfway, "refused": refused}[what](*args)


# ---- from outside


def _git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], stdout=subprocess.PIPE, text=True, check=True).stdout


def _steps(tree: Path) -> list[Path]:
    """The migrations in a copy that no release stands for."""
    found = tree.glob("hoardstuff/*/migrations/[0-9]*.py")
    return sorted(path for path in found if not release_migrations.is_release(path.stem))


class Rehearsal:
    def __init__(self, work: Path):
        self.work, self.data = work, work / "data"
        self.data.mkdir()
        self.environment = {**os.environ, "HOARDSTUFF_DATA_DIR": str(self.data), "HOARDSTUFF_DEBUG": "1"}
        self.environment.pop("DJANGO_SETTINGS_MODULE", None)
        self.wrong = 0

    # copies of HoardStuff

    def _unpack(self, command: list[str], names: str = "") -> Path:
        tree = Path(tempfile.mkdtemp(dir=self.work))
        packed = subprocess.run(command, input=names.encode(), stdout=subprocess.PIPE, check=True).stdout
        subprocess.run(["tar", "-x", "-C", str(tree)], input=packed, check=True)
        return tree

    def at(self, commit: str) -> Path:
        """A commit's number, or the full name of a tag or branch."""
        if subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", commit], capture_output=True).returncode:
            _git("fetch", "-q", "--no-tags", "--depth=1", "origin", commit)
            commit = _git("rev-parse", "FETCH_HEAD").strip()
        return self._unpack(["git", "-C", str(ROOT), "archive", commit])

    def now(self) -> Path:
        """This working copy, with what isn't committed yet."""
        names = _git("ls-files", "-coz", "--exclude-standard").split("\0")
        there = "\n".join(name for name in names if name and (ROOT / name).exists())
        return self._unpack(["tar", "-c", "-C", str(ROOT), "-T", "-"], there)

    def copy(self, tree: Path) -> Path:
        return Path(shutil.copytree(tree, tempfile.mkdtemp(dir=self.work), dirs_exist_ok=True))

    def fold(self, tree: Path, version: str) -> Path:
        """A copy as it would be released."""
        new = self.copy(tree)
        command = [sys.executable, str(SCRIPTS / "release_migrations.py"), "--root", str(new), "make", version]
        said = subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout
        for line in said.splitlines():
            if line and not line.startswith("Wrote "):
                print(f"    {line}")
        return new

    # what is done with the database

    def run(self, tree: Path, *args: str) -> None:
        if subprocess.run([sys.executable, *args], cwd=tree, env=self.environment, check=False).returncode:
            sys.exit(f"{' '.join(args)} failed.")

    def inside(self, tree: Path, what: str, *args: str) -> bool:
        command = [sys.executable, str(Path(__file__).resolve()), "--inside", what, *args]
        return not subprocess.run(command, cwd=tree, env=self.environment, check=False).returncode

    def new(self, tree: Path) -> None:
        if self.environment.get("HOARDSTUFF_DATABASE_URL") and not self.inside(tree, "wipe"):
            sys.exit("The tables can't be dropped.")
        shutil.rmtree(self.data)
        self.data.mkdir()
        self.run(tree, "manage.py", "migrate", "-v0")

    def filled(self, tree: Path) -> None:
        self.new(tree)
        self.run(tree, "manage.py", "demo", "-v0")

    def shape(self, tree: Path) -> dict:
        path = self.work / "shape.json"
        if not self.inside(tree, "shape", str(path)):
            sys.exit("The tables can't be read.")
        return json.loads(path.read_text())

    def same(self, tree: Path, wanted: dict) -> bool:
        found = self.shape(tree)
        for table in sorted(wanted.keys() | found.keys()):
            for part in ("columns", "rules"):
                old, new = (one.get(table, {}).get(part, {}) for one in (wanted, found))
                for name in sorted(old.keys() | new.keys()):
                    if old.get(name) != new.get(name):
                        print(f"- {table}, {name}: {old.get(name)} by the steps, and {new.get(name)} here")
        return found == wanted

    def tell(self, what: str, fine: bool) -> None:
        print(f"{'ok' if fine else 'WRONG'}: {what}", flush=True)
        self.wrong += not fine

    def rehearse(self, name: str, released: dict[str, Path], steps: Path, new: Path, *, strict: bool) -> None:
        how = "strict" if strict else "lenient"
        print(f"\n{name}", flush=True)
        self.filled(steps)
        wanted = self.shape(steps)
        fine = self.inside(new, "upgrade", "strict") and self.same(new, wanted)
        self.tell("the newest test build's database is left as it is", fine)
        self.new(new)
        self.tell("a new database is the same as by the steps", self.same(new, wanted))
        for version, tree in released.items():
            self.filled(tree)
            fine = self.inside(new, "upgrade", how) and self.same(new, wanted)
            self.tell(f"a database of {version} is brought up to date and keeps its data", fine)
        self.new(steps)
        if not self.inside(steps, "stop_halfway"):
            sys.exit("No older test build can be played.")
        self.tell("an older test build's database is refused", self.inside(new, "refused"))


def _versions() -> list[str]:
    """The releases there are, oldest first."""
    names = re.findall(r"refs/tags/(\d+\.\d+\.\d+)$", _git("ls-remote", "--tags", "origin"), flags=re.MULTILINE)
    return sorted(names, key=lambda name: [int(part) for part in name.split(".")])


def _version() -> str:
    return re.search(r'^VERSION = "([\d.]+)"', (ROOT / "hoardstuff/__init__.py").read_text(), re.MULTILINE)[1]


def _stand_in(work: Rehearsal, now: Path) -> tuple[Path, Path]:
    """An old build as if it had been released, and today's with only the steps since then."""
    old, since = work.at(STAND_IN), work.copy(now)
    for path in _steps(old):
        (since / path.relative_to(old)).unlink()
    old = work.fold(old, "0.0.1")
    for path in old.glob("hoardstuff/*/migrations/*_release_*.py"):
        shutil.copy(path, since / path.relative_to(old))
    folder = since / "hoardstuff/inventory/migrations"
    newest = (folder / "latest.txt").read_text().strip()
    (folder / f"{int(newest[:4]) + 1:04}_and_back.py").write_text(AND_BACK % newest)
    return old, since


def main() -> None:
    version = _version()
    with tempfile.TemporaryDirectory(prefix="hoardstuff-release-") as folder:
        work = Rehearsal(Path(folder))
        steps = now = work.now()
        if os.environ.get("HOARDSTUFF_DATABASE_URL") and not work.inside(now, "is_empty"):
            sys.exit("HOARDSTUFF_DATABASE_URL can't be reached or isn't empty. This drops every table in it.")
        made = not _steps(now)  # the release's migrations are here already, and dev still has the steps
        if made:
            steps = work.at(_git("ls-remote", "origin", "refs/heads/dev").split()[0])
            if not _steps(steps):
                print("The database hasn't changed since the last release.")
                return
        new = now if made else work.fold(now, version)
        older = [one for one in _versions() if one != version]
        released = {one: work.at(f"refs/tags/{one}") for one in [*older[:1], *older[-1:]]}
        work.rehearse(f"{version}, as it would be released now", released, steps, new, strict=made)
        if not older and not made:
            old, since = _stand_in(work, now)
            new = work.fold(since, "0.0.2")
            work.rehearse("A release after another", {"the release before": old}, since, new, strict=True)
        if work.wrong:
            sys.exit(f"\n{work.wrong} wrong.")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--inside"]:
        inside(*sys.argv[2:])
    elif len(sys.argv) > 1:
        sys.exit(__doc__)
    else:
        main()
