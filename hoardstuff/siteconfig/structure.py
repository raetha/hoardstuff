"""Compares the database with what this version expects, and adds what is missing.

Migrations change the database. This finds what they can't: a table, column or index that isn't there although
its migration ran, or built-in types that differ. It only ever adds and widens. What it doesn't know or can't put
right without losing something, it reports and leaves alone."""

import logging
from collections.abc import Callable, Iterator
from copy import copy
from dataclasses import dataclass
from functools import partial

from django.apps import apps
from django.core.management import call_command
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader
from django.utils.translation import gettext_lazy as _

log = logging.getLogger(__name__)

# Databases don't all keep these apart, so only a change from one group to another is told.
KINDS = {
    "number": (
        "AutoField", "BigAutoField", "BigIntegerField", "BooleanField", "IntegerField", "PositiveBigIntegerField",
        "PositiveIntegerField", "PositiveSmallIntegerField", "SmallAutoField", "SmallIntegerField",
    ),
    "text": (
        "BinaryField", "CharField", "EmailField", "FileField", "GenericIPAddressField", "JSONField", "SlugField",
        "TextField", "URLField", "UUIDField",
    ),
}  # fmt: skip
KIND = {name: kind for kind, names in KINDS.items() for name in names}


@dataclass(frozen=True)
class Finding:
    what: str
    # Puts it right, given a schema editor. None when that can't be done safely.
    fix: Callable | None = None

    @property
    def fixable(self) -> bool:  # a page would call `fix` to look at it
        return self.fix is not None


def _pending(there) -> bool:
    executor = MigrationExecutor(there)
    return bool(executor.migration_plan(executor.loader.graph.leaf_nodes()))


def unknown_steps(there=connection) -> list[str]:
    """Migrations of ours that ran on this database and that this version doesn't have, nor one in their place."""
    loader = MigrationExecutor(there).loader
    ours = {app for app, name in loader.disk_migrations}
    known = {*loader.disk_migrations, *(step for one in loader.replacements.values() for step in one.replaces)}
    unknown = [step for step in loader.applied_migrations if step[0] in ours and step not in known]
    return sorted(".".join(step) for step in unknown)


class Halfway(Exception):
    """A test build made only some of the changes that a release has in one migration. Neither that one nor what comes
    after it fits this database."""


def refuse_halfway(there=connection) -> None:
    """To be called before anything else looks at the migrations of a database that may be of a test build: Django
    leaves out a migration that stands for others when only some of those ran, and goes on without it."""
    loader = MigrationLoader(there)
    for (_app, name), one in loader.replacements.items():
        ran = [step in loader.applied_migrations for step in one.replaces]
        if any(ran) and not all(ran) and not all(step in loader.disk_migrations for step in one.replaces):
            version = ".".join(name.split("_")[-3:])  # 0022_release_0_1_0
            raise Halfway(
                _("A test build from before %(version)s used this database last, and not the newest one. Start the "
                  "last test build of %(version)s with it once, and then this version.") % {"version": version}
            )  # fmt: skip


def _expected(there) -> list:
    """The models as they were after the last migration that ran here, so that an old database can be checked
    before it is brought up to date."""
    if _pending(there):
        loader = MigrationExecutor(there).loader
        ran = [step for step in loader.applied_migrations if step in loader.graph.nodes]
        known = loader.project_state(ran).apps
    else:
        known = apps
    return [model for model in known.get_models(include_auto_created=True) if model._meta.managed]


def _kind(field) -> str:
    while field.remote_field:
        field = field.target_field
    name = field.get_internal_type()
    return KIND.get(name, name)


class _Table:
    """What is in the database for one model, and what should be."""

    def __init__(self, there, model, cursor):
        self.there, self.model, self.name = there, model, model._meta.db_table
        look = there.introspection
        self.columns = {one.name: one for one in look.get_table_description(cursor, self.name)}
        self.constraints = look.get_constraints(cursor, self.name)
        self.fields = {field.column: field for field in model._meta.local_concrete_fields}
        self.extra = sorted(set(self.columns) - set(self.fields))
        self.missing = [field for column, field in self.fields.items() if column not in self.columns]

    def _by_copying(self, fix: Callable) -> Callable | None:
        """SQLite changes most things by copying the table. A column that Django doesn't know would be lost on the
        way, and one that isn't there would be filled with its own name."""
        return None if self.there.vendor == "sqlite" and (self.extra or self.missing) else fix

    def findings(self) -> Iterator[Finding]:
        for field in self.missing:
            yield self._missing(field)
        for column in self.extra:
            yield self._unknown(column)
        for column, field in self.fields.items():
            if column in self.columns:
                yield from self._differs(field, self.columns[column])
        gone = {field.column for field in self.missing}
        yield from self._rules(gone)
        yield from self._indexes(gone)

    def _missing(self, field) -> Finding:
        what = _("The column %(column)s is missing in %(table)s.") % {"column": field.column, "table": self.name}
        default = self._default(field)
        if not field.unique and (field.null or default is not None):
            simple = self.there.vendor == "sqlite" and default is not None
            return Finding(what, partial(_add_column if simple else _add_field, self.model, field))
        if (field.null or not self._rows()) and not (self.extra or self.missing != [field]):
            return Finding(what, partial(_add_field, self.model, field))
        return Finding(what)

    def _default(self, field):
        return self.there.SchemaEditorClass(self.there).effective_default(field)

    def _rows(self) -> bool:
        with self.there.cursor() as cursor:
            cursor.execute(f"SELECT 1 FROM {self.there.ops.quote_name(self.name)} LIMIT 1")  # not shown
            return cursor.fetchone() is not None

    def _unknown(self, column: str) -> Finding:
        names = {"column": column, "table": self.name}
        if not self.columns[column].null_ok and self.columns[column].default is None:
            return Finding(
                _("%(table)s has a column that this version doesn't know, %(column)s, and nothing can be added there "
                  "without it.") % names
            )  # fmt: skip
        return Finding(_("%(table)s has a column that this version doesn't know: %(column)s.") % names)

    def _differs(self, field, found) -> Iterator[Finding]:
        names = {"column": field.column, "table": self.name}
        try:
            kind = self.there.introspection.get_field_type(found.type_code, found)
        except KeyError:
            return
        if KIND.get(kind, kind) != _kind(field):
            yield Finding(_("The column %(column)s in %(table)s holds another kind of value than expected.") % names)
            return
        old = copy(field)
        if field.null and not found.null_ok and not field.primary_key:
            old.null = False
        size = found.display_size if self.there.vendor == "sqlite" else found.internal_size
        if kind == "CharField" and field.max_length and size and 0 < size < field.max_length:
            old.max_length = size
        if (old.null, old.max_length) != (field.null, field.max_length):
            yield Finding(
                _("The column %(column)s in %(table)s takes less than it should.") % names,
                self._by_copying(lambda editor: editor.alter_field(self.model, old, field)),
            )
        elif found.null_ok and not field.null and not field.primary_key:
            yield Finding(_("The column %(column)s in %(table)s can be empty, and shouldn't be.") % names)

    def _rules(self, gone: set[str]) -> Iterator[Finding]:
        unique = {frozenset(one["columns"]) for one in self.constraints.values() if one["unique"] or one["primary_key"]}
        meta = self.model._meta
        for field in meta.local_concrete_fields:
            if field.unique and field.column not in gone and {field.column} not in unique:
                yield Finding(
                    _("Nothing keeps %(column)s in %(table)s from being there twice.")
                    % {"column": field.column, "table": self.name}
                )
            if field.remote_field and field.db_constraint and field.column not in gone:
                if not any(
                    one["foreign_key"] and one["columns"] == [field.column] for one in self.constraints.values()
                ):
                    yield Finding(
                        _("Nothing checks what %(column)s in %(table)s points to.")
                        % {"column": field.column, "table": self.name}
                    )
        for rule in meta.constraints:
            columns = {meta.get_field(name).column for name in getattr(rule, "fields", ())}
            if rule.name in self.constraints or columns & gone:
                continue
            yield Finding(
                _("The rule %(name)s is missing in %(table)s.") % {"name": rule.name, "table": self.name},
                self._by_copying(partial(_add_rule, self.model, rule)),
            )

    def _indexes(self, gone: set[str]) -> Iterator[Finding]:
        there = [one["columns"] for one in self.constraints.values() if one["index"] or one["unique"]]
        meta = self.model._meta
        for index in meta.indexes:
            columns = [meta.get_field(name).column for name, order in index.fields_orders]
            if columns not in there and not set(columns) & gone:
                yield self._no_index(columns, partial(_add_index, self.model, index))
        for field in meta.local_concrete_fields:
            wanted = field.db_index and not field.unique and field.column not in gone
            if wanted and not any(columns[:1] == [field.column] for columns in there):
                yield self._no_index([field.column], partial(_index_field, self.model, field))

    def _no_index(self, columns: list[str], add: Callable) -> Finding:
        names = {"columns": ", ".join(columns), "table": self.name}
        return Finding(_("The index on %(columns)s is missing in %(table)s, which makes it slower.") % names, add)


def _add_field(model, field, editor) -> None:
    editor.add_field(model, field)


def _add_column(model, field, editor) -> None:
    """For SQLite, without copying the table. The default stays behind in the database, where it does no harm."""
    sql, params = editor.column_sql(model, field)
    if check := field.db_parameters(editor.connection)["check"]:
        sql += f" CHECK ({check})"  # not shown
    default = editor.quote_value(editor.effective_default(field))
    names = [editor.quote_name(name) for name in (model._meta.db_table, field.column)]
    editor.execute(f"ALTER TABLE {names[0]} ADD COLUMN {names[1]} {sql} DEFAULT {default}", params or None)  # not shown


def _add_rule(model, rule, editor) -> None:
    editor.add_constraint(model, rule)


def _add_index(model, index, editor) -> None:
    editor.add_index(model, index)


def _index_field(model, field, editor) -> None:
    for sql in editor._field_indexes_sql(model, field):
        editor.execute(sql)


def _tables(there, expected: list) -> tuple[list, list]:
    """The models that have their table, and those that don't. The table between two models that comes along with
    one of them is left out when that one is missing too."""
    with there.cursor() as cursor:
        names = set(there.introspection.table_names(cursor))
    have = [model for model in expected if model._meta.db_table in names]
    lack = [model for model in expected if model._meta.db_table not in names]
    labels = {model._meta.label for model in lack}
    return have, [
        model for model in lack if not model._meta.auto_created or model._meta.auto_created._meta.label not in labels
    ]


def _check(there) -> list[Finding]:
    have, lack = _tables(there, _expected(there))
    found = [
        Finding(_("The table %(table)s is missing.") % {"table": model._meta.db_table}, partial(_create, model))
        for model in lack
    ]
    with there.cursor() as cursor:
        looked = [_Table(there, model, cursor) for model in have]
    for table in looked:
        found += table.findings()
    return found


def _create(model, editor) -> None:
    editor.create_model(model)


def _types(there) -> list[Finding]:
    from hoardstuff.inventory import builtin_types
    from hoardstuff.inventory.models import CollectionType

    if builtin_types.outdated(there.alias):
        return [
            Finding(_("The built-in types differ from this version's."), lambda editor: builtin_types.save(there.alias))
        ]
    known = [spec["slug"] for spec in builtin_types.BUILTIN_TYPES]
    return [
        Finding(_("The type %(name)s isn't built in any more.") % {"name": kind.name})
        for kind in CollectionType.objects.using(there.alias).filter(builtin=True).exclude(slug__in=known)
    ]


def check(there=connection) -> list[Finding]:
    """What is different from what this version expects. Empty when all is well, and for a new database."""
    if not MigrationExecutor(there).loader.applied_migrations:
        return []
    found = _check(there)
    if not found and not _pending(there):  # the types can only be read from a table that is whole
        found = _types(there)
    return found


def _put_right(there, found: list[Finding]) -> bool:
    done = False
    creating = [one for one in found if one.fix and getattr(one.fix, "func", None) is _create]
    # Tables together, since they can point at each other. Everything else by itself, so that one that fails
    # doesn't stop the others.
    for some in [creating, *([one] for one in found if one.fix and one not in creating)]:
        try:
            with there.schema_editor() as editor:
                for one in some:
                    one.fix(editor)
        except DatabaseError as error:
            log.warning("The database couldn't be put right. %s %s", " ".join(str(one.what) for one in some), error)
        else:
            done = done or bool(some)
            for one in some:
                log.warning("Put right in the database: %s", one.what)
    return done


def repair(there=connection) -> list[Finding]:
    """Puts right what can be without losing anything, and gives what is left."""
    found = check(there)
    # Again after each round: a new column can lack its index, and the types wait for their table.
    for _round in range(4):
        if not any(one.fixable for one in found) or not _put_right(there, found):
            break
        found = check(there)
    return found


def bring_up_to_date() -> list[Finding]:
    """Gets the database ready for this version, when HoardStuff starts. Gives what couldn't be put right.

    Repairs come first, as the migrations expect to find what earlier ones made."""
    from hoardstuff.backups import making

    refuse_halfway()
    MigrationLoader(connection).check_consistent_history(connection)
    making.before_an_update(repairs=any(one.fixable for one in check()))
    repair()
    call_command("migrate", interactive=False, verbosity=0)
    return repair()
