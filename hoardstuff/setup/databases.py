"""Choosing the database on a new server.

Its address goes in a file in the data folder (env.database_address), since it can't be in the database itself.
An administrator's name and password for the database server are only used here, and never kept."""

import logging
import os
import secrets
import signal
import sys
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import quote

import psycopg
import pymysql
from django.conf import settings
from django.core.management import call_command
from django.db import DatabaseError
from django.utils.translation import gettext as _
from psycopg import sql

from hoardstuff import env, packages
from hoardstuff.accounts.models import User
from hoardstuff.https.certificate import write
from hoardstuff.packages import installed
from hoardstuff.siteconfig import structure
from hoardstuff.siteconfig.copying import known_as
from hoardstuff.siteconfig.models import Setting

log = logging.getLogger("hoardstuff.setup")

ALIAS = "chosen"
PATIENCE = 5  # seconds the database server gets to answer
USER_EXISTS, NO_ANSWER = 1396, 2003  # MariaDB's numbers for them
_one_at_a_time = threading.Lock()


class Failed(Exception):
    """Why a database can't be used. The message is shown to the person."""


class HasAccounts(Failed):
    """It is a HoardStuff database that people use already."""


@dataclass(frozen=True)
class Kind:
    key: str  # what its addresses start with
    name: str
    port: int
    admin: str
    commands: str  # what makes a database by hand


KINDS = {
    kind.key: kind
    for kind in (
        Kind(
            "postgres", "PostgreSQL", 5432, "postgres",
            "CREATE ROLE hoardstuff LOGIN PASSWORD '%s';\n"  # not shown
            "CREATE DATABASE hoardstuff OWNER hoardstuff\n  TEMPLATE template0 ENCODING 'UTF8';",
        ),
        Kind(
            "mariadb", "MariaDB", 3306, "root",
            "CREATE DATABASE hoardstuff CHARACTER SET utf8mb4;\n"  # not shown
            "CREATE USER 'hoardstuff'@'%%' IDENTIFIED BY '%s';\n"
            "GRANT ALL PRIVILEGES ON hoardstuff.* TO 'hoardstuff'@'%%';",
        ),
    )
}  # fmt: skip


@dataclass(frozen=True)
class Server:
    kind: Kind
    host: str
    port: int

    def address(self, name: str, user: str, password: str) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        user, password, name = (quote(part, safe="") for part in (user, password, name))
        return f"{self.kind.key}://{user}:{password}@{host}:{self.port}/{name}"

    def why(self, error: Exception) -> str:
        """What the server or its driver said, with a hint for the mistake that is easily made in a container.
        Also puts it in the log, where someone looks who missed it on the page."""
        said = str(error.args[-1] if isinstance(error, pymysql.MySQLError) and error.args else error)
        said = said.strip().partition("\n")[0].strip() or type(error).__name__
        log.warning("%s at %s port %s can't be used: %s", self.kind.name, self.host, self.port, said)
        if self.kind.key == "mariadb":
            answered = error.args[:1] != (NO_ANSWER,)
        else:  # a refused sign-in has no code, but does have PostgreSQL's word for it
            answered = "FATAL: " in said or getattr(error.__cause__ or error, "sqlstate", None)
        if not answered and self.host in ("localhost", "127.0.0.1", "::1"):
            here = _("In a container, localhost is that container itself. Use the database's own name or address.")
            return f"{said.rstrip('.')}. {here}"
        return said


# ---- making one


@contextmanager
def _postgres(server: Server, admin: str, password: str, name: str, own: str):
    with psycopg.connect(
        host=server.host, port=server.port, user=admin, password=password, dbname="postgres",
        connect_timeout=PATIENCE, autocommit=True,
    ) as there:  # fmt: skip
        taken = there.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s UNION ALL SELECT 1 FROM pg_database WHERE datname = %s",
            [name, name],
        ).fetchone()
        if taken:
            raise Failed(_("There is already a database or user named %(name)s. Pick another name.") % {"name": name})
        both = sql.Identifier(name)
        # Worked out here, so that the password itself isn't in the server's log.
        kept = there.pgconn.encrypt_password(own.encode(), name.encode(), b"scram-sha-256").decode()
        there.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(both, sql.Literal(kept)))
        try:
            if not there.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user").fetchone()[0]:
                there.execute(sql.SQL("GRANT {} TO CURRENT_USER").format(both))  # to give it a database
            there.execute(sql.SQL("CREATE DATABASE {} OWNER {} TEMPLATE template0 ENCODING 'UTF8'").format(both, both))
            yield
        except BaseException:
            there.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(both))
            there.execute(sql.SQL("DROP ROLE {}").format(both))
            raise


@contextmanager
def _mariadb(server: Server, admin: str, password: str, name: str, own: str):
    with (
        pymysql.connect(
            host=server.host, port=server.port, user=admin, password=password, connect_timeout=PATIENCE,
            charset="utf8mb4", autocommit=True,
        ) as there,
        there.cursor() as cursor,
    ):  # fmt: skip
        cursor.execute("SELECT 1 FROM information_schema.schemata WHERE schema_name = %s", [name])  # not shown
        taken = cursor.fetchone()
        if not taken:
            try:
                cursor.execute("CREATE USER %s@'%%' IDENTIFIED BY %s", [name, own])  # not shown
            except pymysql.err.OperationalError as error:
                if error.args[0] != USER_EXISTS:
                    raise
                taken = True
        if taken:
            raise Failed(_("There is already a database or user named %(name)s. Pick another name.") % {"name": name})
        made = False
        try:
            # The name has only letters, digits and _, which stands for any letter in a GRANT.
            cursor.execute(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4")
            made = True
            pattern = name.replace("_", r"\_")
            cursor.execute(f"GRANT ALL PRIVILEGES ON `{pattern}`.* TO %s@'%%'", [name])
            yield
        except BaseException:
            if made:
                cursor.execute(f"DROP DATABASE `{name}`")
            cursor.execute("DROP USER %s@'%%'", [name])
            raise


def make(server: Server, admin: str, password: str, name: str) -> None:
    """Makes a database, and a user who can only use that, with an administrator's rights, and chooses it.
    What it made goes away again if anything fails."""
    own = secrets.token_urlsafe(24)
    making = {"postgres": _postgres, "mariadb": _mariadb}[server.kind.key]
    try:
        with making(server, admin, password, name, own):
            choose(server.address(name, name, own), server)
    except (psycopg.Error, pymysql.MySQLError) as error:
        raise Failed(server.why(error)) from error


# ---- using one


def _look(there) -> bool:
    """Whether a database has accounts in it. Refuses one that is something else's, or too new."""
    tables = set(there.introspection.table_names())
    if not tables:
        return False
    if not {"django_migrations", User._meta.db_table, Setting._meta.db_table} <= tables:
        raise Failed(_("There is something else in that database. HoardStuff needs one of its own."))
    try:
        structure.refuse_halfway(there)
    except structure.Halfway as error:
        raise Failed(str(error)) from None
    if structure.unknown_steps(there):
        raise Failed(_("That database is from a newer version of HoardStuff. Update this one first."))
    with there.cursor() as cursor:
        cursor.execute(f"SELECT 1 FROM {there.ops.quote_name(User._meta.db_table)} LIMIT 1")
        return cursor.fetchone() is not None


def choose(address: str, server: Server | None = None, *, with_accounts: bool = False) -> None:
    """Gets a database ready and has HoardStuff use it from now on. An empty address is SQLite."""
    if address == env.database_address(settings.DATA_DIR):
        return
    config = env.database(address, settings.DATA_DIR)
    if address:
        config["OPTIONS"]["connect_timeout"] = PATIENCE
    with _one_at_a_time:
        try:
            with known_as(ALIAS, config) as there:
                used = _look(there)
                if used and not with_accounts:
                    raise HasAccounts(_("There are HoardStuff accounts in that database already."))
                call_command("migrate", database=ALIAS, interactive=False, verbosity=0)
                if not used:  # what was filled in before going back to this step
                    for one in Setting.objects.all():
                        Setting.objects.using(ALIAS).update_or_create(key=one.key, defaults={"value": one.value})
        except DatabaseError as error:
            raise Failed(server.why(error) if server else str(error)) from error
        if used:  # which packages its people had on was in the data folder that it had
            installed.choose(on=packages.usual())
        path = settings.DATA_DIR / env.CHOSEN_DATABASE
        if address:
            write(path, address.encode())
        else:
            path.unlink(missing_ok=True)
    log.info("HoardStuff now uses %s", server.kind.name if server else "SQLite")
    _start_again()


def changing() -> bool:
    """Whether another database was chosen than the one this process uses."""
    return env.database_address(settings.DATA_DIR) != settings.DATABASE_ADDRESS


def _start_again() -> None:
    """Has gunicorn replace its workers, which read the settings anew. A request that is busy is finished first."""
    if "gunicorn.arbiter" in sys.modules:
        os.kill(os.getppid(), signal.SIGHUP)
