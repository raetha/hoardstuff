"""Opens a database that anyone may have made.

A SQLite file is more than rows: its layout is SQL, which SQLite runs when it reads or writes a table. So nothing is
read from one before its layout is known to be only tables and indexes, SQLite's guards against such files are on,
and what HoardStuff goes on with is never that file but a new one, with only the rows copied (restoring.py)."""

import re
import sqlite3
from contextlib import closing
from pathlib import Path

from django.utils.translation import gettext as _

from . import Failed

# SQLite itself writes the start of these, always the same way. A virtual table, a view or a trigger can hide behind
# a comment or an odd space there, and SQLite still takes it for one.
PLAIN = re.compile(r'CREATE (TABLE|INDEX|UNIQUE INDEX) ["\w]')
LONGEST_VALUE = 100_000_000  # bytes. SQLite's own limit is a billion.
LONGEST_SQL = 1_000_000
DEEPEST = 100  # parts of an expression inside each other. HoardStuff's layout has a few.


def guard(there: sqlite3.Connection) -> None:
    """Has SQLite trust nothing in the file. Before anything is asked of it."""
    there.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    there.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
    there.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
    there.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_VIEW, False)
    there.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, LONGEST_VALUE)
    there.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, LONGEST_SQL)
    there.execute("PRAGMA cell_size_check=ON")


def _strange(there: sqlite3.Connection) -> bool:
    """HoardStuff has no triggers, views, virtual tables or generated columns. They would do things nobody asked for,
    and most holes that are found in SQLite are in those."""
    tables = []
    for kind, name, sql in there.execute("SELECT type, name, sql FROM sqlite_master"):  # not shown
        if kind not in ("table", "index") or sql is not None and not PLAIN.match(sql):
            return True
        if kind == "table":
            tables.append(name)
    generated = "SELECT count(*) FROM pragma_table_xinfo(?) WHERE hidden != 0"  # not shown
    return any(there.execute(generated, [name]).fetchone()[0] for name in tables)


def look(database: Path) -> None:
    """Failed when this isn't a whole database with only tables and indexes in it."""
    try:
        with closing(sqlite3.connect(f"{database.absolute().as_uri()}?mode=ro&immutable=1", uri=True)) as there:
            there.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, DEEPEST)
            guard(there)
            if _strange(there):
                raise Failed(_("This isn't a whole HoardStuff backup."))
            if there.execute("PRAGMA quick_check").fetchone()[0] == "ok":
                return
    except sqlite3.Error:
        pass
    raise Failed(_("The database is damaged."))
