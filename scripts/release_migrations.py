#!/usr/bin/env python3
"""Folds the migrations made since the last release into one for each app, with only what differs:

    scripts/release_migrations.py make 0.2.0        # writes them. Read each before it is committed
    scripts/release_migrations.py check             # whether each says why it deletes what it deletes
    scripts/release_migrations.py check --release   # also that no step is left
    scripts/release_migrations.py unused            # tables and columns that nothing seems to use

A migration on dev is a step. The one of a release compares the last release with now, so what was added and dropped
in between never happens, and what was dropped and wanted back after all is never dropped. It names the steps that it
stands for in `replaces`, and they are removed. A database of a test build that has run all of them is left as it is.
One that has run only some is refused (`siteconfig/structure.py`): it needs the last test build first.

`--root <folder>` works on another copy of HoardStuff. See "Migrations" in docs/development.md."""

import argparse
import ast
import importlib
import inspect
import os
import re
import subprocess
import sys
import tempfile
from copy import copy
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RELEASE = re.compile(r"\d{4}_release_(\d+)_(\d+)_(\d+)")
BEFORE = "before"  # in place of a migration's name: that of the last release


def is_release(name: str) -> bool:
    return RELEASE.fullmatch(name) is not None


# ---- what there is


class Here:
    """The migrations on disk: those of releases, and the steps that no release stands for yet."""

    def __init__(self):
        from django.apps import apps
        from django.db.migrations.loader import MigrationLoader

        self.ours = {one.label for one in apps.get_app_configs() if one.name.startswith("hoardstuff.")}
        self.loader = MigrationLoader(None)  # in its graph, a release stands in for its steps
        self.disk = {key: one for key, one in self.loader.disk_migrations.items() if key[0] in self.ours}
        self.releases = {key: one for key, one in self.disk.items() if is_release(key[1])}
        full = self.loader.graph._generate_plan(self.loader.graph.leaf_nodes(), at_end=True)
        self.order = [key for key in full if key in self.disk]
        self.steps = [key for key in self.order if key not in self.releases]
        self.last = {}
        for key in self.order:
            if key in self.releases:
                self.last[key[0]] = key

    def released(self):
        """The models as the last release had them."""
        others = [key for key in self.loader.graph.leaf_nodes() if key[0] not in self.ours]
        return self.loader.project_state([*others, *self.last.values()])

    def before(self, key: tuple):
        """The models as they were just before a migration."""
        return self.loader.project_state(key, at_end=False)


# ---- what differs


def renames(before, steps: list) -> list[tuple]:
    """(app, operation) for what has another name now than in the last release, however often it changed."""
    from django.db import migrations

    models = {key: key for key in before.models}  # what it is called now: what it was called
    fields = {(*key, name): (*key, name) for key, model in before.models.items() for name in model.fields}
    names = {key: model.name for key, model in before.models.items()}
    for step in steps:
        app = step.app_label
        for one in step.operations:
            if isinstance(one, migrations.RenameModel):
                old, new = (app, one.old_name_lower), (app, one.new_name_lower)
                if old in models:
                    models[new], names[new] = models.pop(old), one.new_name
                    for key in [key for key in fields if key[:2] == old]:
                        fields[(*new, key[2])] = fields.pop(key)
            elif isinstance(one, migrations.DeleteModel):
                models.pop((app, one.name_lower), None)
                fields = {key: was for key, was in fields.items() if key[:2] != (app, one.name_lower)}
            elif isinstance(one, migrations.RenameField):
                was = fields.pop((app, one.model_name_lower, one.old_name), None)
                if was:
                    fields[(app, one.model_name_lower, one.new_name)] = was
            elif isinstance(one, migrations.RemoveField):
                fields.pop((app, one.model_name_lower, one.name), None)
    found = [
        (was[0], migrations.RenameModel(before.models[was].name, names[now]))
        for now, was in models.items()
        if now != was
    ]
    taken = {(was[0], was[1], name) for was in models.values() for name in before.models[was].fields}
    for now, was in fields.items():
        if now[2] == was[2]:
            continue
        if (*was[:2], now[2]) in taken:
            sys.exit(f"{was[1]}.{was[2]} is now called {now[2]}, which was the name of another field. Do that by hand.")
        found.append((now[0], migrations.RenameField(names[now[:2]], was[2], now[2])))
    return found


def _defaults(steps: list) -> dict:
    """What the steps put in a new column that can't be empty, for the things that were there."""
    from django.db import migrations

    return {
        (step.app_label, one.model_name_lower, one.name): one.field
        for step in steps
        for one in step.operations
        if isinstance(one, (migrations.AddField, migrations.AlterField)) and one.field.has_default()
    }


def _loosened(one):
    """A new column that is filled first and only then gets its rules, as two operations."""
    from django.db import migrations

    loose = copy(one.field)
    loose.null, loose._unique = True, False
    loose.default = type(one.field)().default
    name = one.model_name_lower
    return migrations.AddField(name, one.name, loose), migrations.AlterField(name, one.name, one.field)


def _data_steps(steps: list) -> list:
    from django.db import migrations

    return [(step, one) for step in steps for one in step.operations if isinstance(one, migrations.RunPython)]


def differences(here: Here, to) -> tuple[dict, list[str]]:
    """The operations of each app that make the last release's tables into those of now, and what a person has to do."""
    from django.db import migrations
    from django.db.migrations.autodetector import MigrationAutodetector
    from django.db.migrations.questioner import MigrationQuestioner

    todo = []
    steps = [here.disk[key] for key in here.steps]
    defaults = _defaults(steps)

    class Answers(MigrationQuestioner):
        """Nothing is ever taken for a rename by its looks: `renames` knows those."""

        def ask_not_null_addition(self, field_name, model_name):
            return None  # filled in below

        ask_auto_now_add_addition = ask_not_null_alteration = ask_not_null_addition

    before = here.released()
    moved = renames(before, steps)
    for app, one in moved:
        one.state_forwards(app, before)
    detector = MigrationAutodetector(before, to, Answers())
    made = {app: some for app, some in detector._detect_changes(graph=here.loader.graph).items() if app in here.ours}
    result = {}
    for app in {*made, *(app for app, _name in here.steps), *(app for app, _one in moved)}:
        operations = [one for owner, one in moved if owner == app]
        needs = set()
        rules_after = []
        for migration in made.get(app, []):
            needs |= {(name, "") if name in here.ours else (name, there) for name, there in migration.dependencies}
            for one in migration.operations:
                if isinstance(one, migrations.AddField) and not one.field.many_to_many:
                    where = (app, one.model_name_lower, one.name)
                    there = (app, one.model_name_lower) in before.models
                    stepped = defaults.get(where)
                    if there and one.field.unique and not one.field.null:
                        one, after = _loosened(one)
                        rules_after.append(after)
                    elif there and not one.preserve_default:  # Django found no default to fill it with
                        if stepped:
                            one.field = copy(one.field)
                            one.field.default = stepped.default
                        else:
                            one, after = _loosened(one)
                            rules_after.append(after)
                            todo.append(
                                f"{app}: say what {'.'.join(where[1:])} is for the rows that are there already."
                            )
                elif isinstance(one, migrations.AlterField) and not one.preserve_default:
                    one.preserve_default = True
                    one.field = copy(one.field)
                    one.field.default = type(one.field)().default
                    todo.append(f"{app}: {one.model_name_lower}.{one.name} can't be empty now. Fill it before that.")
                    rules_after.append(one)
                    continue
                operations.append(one)
        result[app] = {"operations": operations, "needs": needs - {(app, "")}, "after": rules_after, "data": []}
    if here.releases:  # before the first, no data is there to change
        for step, one in _data_steps(steps):
            result[step.app_label]["data"].append((step, one))
            result[step.app_label]["needs"] |= {(app, "") for app, _ in step.dependencies if app in here.ours} - {
                (step.app_label, "")
            }
    _moved_first(here, before, result)
    for app, some in result.items():
        for step, one in some["data"]:
            todo.append(f"{app}: read {one.code.__name__}, from {step.name}. Is it right for the last release's data?")
        some["operations"] = _in_order(**{name: some[name] for name in ("operations", "data", "after")})
    return result, todo


def _moved_first(here: Here, before, result: dict) -> None:
    """Data that a step moves to another app is there until that is done: the app that it leaves waits for the one that
    takes it, which then only needs what the last release had. One of the steps says so, by what it depends on."""
    for app, some in result.items():
        for other in {step for step, _name in some["needs"]} if some["data"] else ():
            leaves = any(key[0] == other and app in dict(here.disk[key].dependencies) for key in here.steps)
            if leaves and other in here.last and other in result and _known_to(before, other, some["operations"]):
                some["needs"] = some["needs"] - {(other, "")} | {(other, BEFORE)}
                result[other]["needs"] |= {(app, "")}


def _known_to(before, app: str, operations: list) -> bool:
    """Whether every table of an app that these name was there in the last release."""
    fields = [field for one in operations for _name, field in getattr(one, "fields", ())]
    fields += [one.field for one in operations if hasattr(one, "field")]
    named = [str(field.remote_field.model).lower() for field in fields if field.remote_field]
    return all(tuple(name.split(".")) in before.models for name in named if name.startswith(f"{app}."))


def _in_order(operations: list, data: list, after: list) -> list:
    """What drops something comes last, so that a data step can still read it."""
    from django.db import migrations

    if not data and not after:
        return operations
    added = {
        (one.model_name_lower, one.name.lower()) for one in operations if isinstance(one, migrations.AddField)
    }  # another field with the name of one that goes has to wait for that

    def drops(one) -> bool:
        if isinstance(one, migrations.RemoveField):
            return (one.model_name_lower, one.name.lower()) not in added
        return isinstance(one, migrations.DeleteModel)

    late = [one for one in operations if drops(one)]
    return [*(one for one in operations if one not in late), *(one for _step, one in data), *after, *late]


# ---- what is lost


def _narrower(old, new) -> bool:
    if old.many_to_many or new.many_to_many or old.remote_field or new.remote_field:
        return bool(old.remote_field) != bool(new.remote_field) or old.many_to_many != new.many_to_many
    if old.get_internal_type() != new.get_internal_type():
        return True
    return bool(new.max_length and (not old.max_length or new.max_length < old.max_length))


def losses(before, migration) -> list[str]:
    """What of the last release's data a migration deletes, or could cut off."""
    from django.db import migrations

    state, lost = before.clone(), []
    new = set()  # what the migration makes itself has nothing in it to lose
    for one in migration.operations:
        app = migration.app_label
        if isinstance(one, migrations.CreateModel):
            new.add(one.name_lower)
        elif isinstance(one, migrations.RenameModel) and one.old_name_lower in new:
            new.add(one.new_name_lower)
        elif isinstance(one, migrations.DeleteModel) and one.name_lower not in new:
            lost.append(f"{app}.{one.name_lower}")
        elif isinstance(one, migrations.RemoveField) and one.model_name_lower not in new:
            lost.append(f"{app}.{one.model_name_lower}.{one.name}")
        elif isinstance(one, migrations.AlterField) and one.model_name_lower not in new:
            if _narrower(state.models[app, one.model_name_lower].fields[one.name], one.field):
                lost.append(f"{app}.{one.model_name_lower}.{one.name}")
        one.state_forwards(app, state)
    return lost


# ---- writing


def _own_code(module) -> tuple[list[str], list[str]]:
    """A step's imports, and whatever else is in it beside the migration."""
    text = inspect.getsource(module)
    imports, code = [], []
    for one in ast.parse(text).body:
        if isinstance(one, (ast.Import, ast.ImportFrom)):
            imports.append(ast.get_source_segment(text, one))
        elif isinstance(one, ast.ClassDef) and one.name == "Migration":
            continue
        elif not (isinstance(one, ast.Expr) and isinstance(one.value, ast.Constant)):
            start = min([one.lineno, *(mark.lineno for mark in getattr(one, "decorator_list", []))])
            code.append("\n".join(text.splitlines()[start - 1 : one.end_lineno]))
    return imports, code


def _text(migration, data: list, lost: list[str], version: str) -> str:
    from django.db.migrations.writer import MigrationWriter

    text = MigrationWriter(migration, include_header=False).as_string()
    text = re.sub(r"# Functions from the following migrations.*?(?=\n\n)", "", text, flags=re.DOTALL)
    imports, code = [], []
    for step in dict.fromkeys(step for step, _one in data):
        module = importlib.import_module(step.__module__)
        text = text.replace(f"{module.__name__}.", "")
        more, own = _own_code(module)
        imports += more
        code += [f"# from {step.name}\n{one}" for one in own]
    head, body = text.split("class Migration(", 1)
    if lost:
        said = "".join(f'        "{one}": "",\n' for one in lost)
        body = body.replace("    dependencies = [", f"    deletes = {{\n{said}    }}\n\n    dependencies = [", 1)
    about = f'"""What changed in the database from the release before to {version}."""\n\n'
    parts = [about, head.strip(), "\n", "\n".join(imports), "\n\n\n", "\n\n\n".join(code), "\n\n\nclass Migration("]
    return "".join(parts) + body


def _tidy(paths: list[Path]) -> None:
    """The way the other files look. Two steps can also bring the same import."""
    ruff = [sys.executable, "-m", "ruff"]
    names = [str(path) for path in paths]
    subprocess.run([*ruff, "check", "-q", "--fix", *names], check=True)
    subprocess.run([*ruff, "format", "-q", *names], check=True)


def _folder(app: str) -> Path:
    from django.apps import apps

    return Path(apps.get_app_config(app).path) / "migrations"


def make(version: str) -> list[str]:
    """Writes a release's migrations and removes the steps. Gives what is left to do by hand."""
    from django.db import migrations

    here = Here()
    if not here.steps:
        print("Nothing changed in the database since the last release.")
        return []
    ending = f"_release_{version.replace('.', '_')}"
    if any(key[1].endswith(ending) for key in here.releases):
        sys.exit(f"There are migrations of {version} already. Delete those to make them anew.")
    found, todo = differences(here, here.loader.project_state())
    names = {}
    for app in found:
        numbers = [int(name[:4]) for owner, name in here.disk if owner == app]
        names[app] = f"{max(numbers) + 1:04}{ending}"

    def at(app: str, which: str) -> tuple | None:
        return (app, names[app]) if app in names and which != BEFORE else here.last.get(app)

    first = {app: {to for to, name in some["needs"] if to in names and name != BEFORE} for app, some in found.items()}

    try:
        list(TopologicalSorter(first).static_order())
    except CycleError as error:
        apps = " -> ".join(error.args[1])
        sys.exit(f"These apps need each other: {apps}. Leave one of the keys between them for a release after.")

    written = []
    before = here.released()
    for app, some in found.items():
        needs = {at(to, name) if to in here.ours else (to, name) for to, name in some["needs"]} - {None}
        if app in here.last:
            needs.add(here.last[app])
        shape = {
            "replaces": [key for key in here.steps if key[0] == app],
            "dependencies": sorted(needs),
            "operations": some["operations"],
            "initial": app not in here.last,
        }
        migration = type("Migration", (migrations.Migration,), shape)(names[app], app)
        lost = losses(before, migration)
        todo += [f"{app}: {one} is deleted or cut off. Is that meant, and why? Say it in `deletes`." for one in lost]
        path = _folder(app) / f"{names[app]}.py"
        path.write_text(_text(migration, some["data"], lost, version))
        (_folder(app) / "latest.txt").write_text(f"{names[app]}\n")
        written.append(path)
    for app, name in here.steps:
        (_folder(app) / f"{name}.py").unlink()
    _tidy(written)
    for path in written:
        print(f"Wrote {path}")
    return todo


# ---- checking


def check(*, release: bool = False) -> list[str]:
    """What isn't settled in the migrations of releases."""
    here = Here()
    wrong = [f"{app}.{name} isn't in the migration of a release" for app, name in here.steps] if release else []
    for (app, name), migration in here.releases.items():
        lost, said = losses(here.before((app, name)), migration), getattr(migration, "deletes", {})
        wrong += [f"{app}.{name} deletes {one}, and `deletes` doesn't say why" for one in lost if not said.get(one)]
    return wrong


def _of_django(base) -> bool:
    return hasattr(base, "_meta") and base.__module__.startswith("django.")


def unused() -> list[str]:
    """Tables and columns whose name is in no code but the models'. Only a hint: look before you drop one."""
    from django.apps import apps

    said = {}
    for path in (ROOT / "hoardstuff").rglob("*"):
        if path.suffix in (".py", ".html", ".js", ".txt") and "migrations" not in path.parts and path.is_file():
            for word in set(re.findall(r"\w+", path.read_text())):
                said.setdefault(word, set()).add(path)
    found = []
    for model in apps.get_models(include_auto_created=False):
        if not model.__module__.startswith("hoardstuff."):
            continue
        home = Path(inspect.getfile(model))
        words = home.read_text()
        names = {model.__name__: {model.__name__}}
        theirs = {one.name for base in model.__mro__[1:] if _of_django(base)
                  for one in base._meta.local_fields}  # fmt: skip
        for field in model._meta.local_fields:
            if not field.primary_key and field.name not in theirs:
                names[f"{model.__name__}.{field.name}"] = {field.name, field.attname}
        for name, ways in names.items():
            elsewhere = any(said.get(way, set()) - {home} for way in ways)
            if not elsewhere and sum(len(re.findall(rf"\b{way}\b", words)) for way in ways) < 2:
                found.append(f"{model._meta.app_label}: {name}")
    return found


def main() -> None:
    global ROOT
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=ROOT)
    does = parser.add_subparsers(dest="do", required=True)
    does.add_parser("make").add_argument("version")
    does.add_parser("check").add_argument("--release", action="store_true")
    does.add_parser("unused")
    asked = parser.parse_args()
    if asked.do == "make" and not re.fullmatch(r"\d+\.\d+\.\d+", asked.version):
        parser.error("a version is three numbers, such as 0.2.0")
    ROOT = asked.root.resolve()
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="hoardstuff-migrations-") as data:  # no database is opened
        os.environ.update(DJANGO_SETTINGS_MODULE="hoardstuff.settings", HOARDSTUFF_DATA_DIR=data, HOARDSTUFF_DEBUG="1")
        import django

        django.setup()
        if asked.do == "make":
            if todo := make(asked.version):
                print("\nTo do by hand:\n" + "\n".join(f"- {one}" for one in todo))
        elif asked.do == "unused":
            print("\n".join(unused()) or "Everything is mentioned somewhere.")
        elif wrong := check(release=asked.release):
            sys.exit("Migrations of releases:\n" + "\n".join(f"- {one}" for one in wrong))


if __name__ == "__main__":
    main()
