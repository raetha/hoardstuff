"""Moves a server to another database: copies everything into the one HoardStuff is set up with now."""

from contextlib import contextmanager
from itertools import batched

from django.apps import apps
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.core.management.color import no_style
from django.db import DatabaseError, connections, transaction
from django.db.migrations.executor import MigrationExecutor

from hoardstuff import env
from hoardstuff.accounts.models import User
from hoardstuff.files import keeping

OLD, NEW = "old", "default"
AT_A_TIME = 500


@contextmanager
def _dates_as_they_were(models):
    """Without this, Django would put today in every "added at" and "changed at"."""
    names = ("auto_now", "auto_now_add")
    stamps = [(f, name) for model in models for f in model._meta.local_fields for name in names if getattr(f, name, 0)]
    for field, name in stamps:
        setattr(field, name, False)
    try:
        yield
    finally:
        for field, name in stamps:
            setattr(field, name, True)


def _connect(address: str) -> None:
    config = env.database(address, settings.DATA_DIR)
    if config["ENGINE"].endswith("sqlite3") and not config["NAME"].exists():
        raise CommandError(f"There is no SQLite database at {config['NAME']}.")
    now = settings.DATABASES[NEW]
    if all(str(config.get(part, "")) == str(now.get(part, "")) for part in ("ENGINE", "NAME", "HOST", "PORT")):
        raise CommandError(
            "That is the database HoardStuff uses now. Set HOARDSTUFF_DATABASE_URL to the new one first."
        )
    connections.settings[OLD] = connections.configure_settings({NEW: {}, OLD: config})[OLD]


def _insert(model, rows) -> None:
    try:
        with transaction.atomic(using=NEW):
            model._base_manager.using(NEW).bulk_create(rows)
    except DatabaseError:
        for row in rows:  # one by one, to say which it is
            try:
                with transaction.atomic(using=NEW):
                    model._base_manager.using(NEW).bulk_create([row])
            except DatabaseError as error:
                raise CommandError(
                    f"The new database doesn't take {model._meta.verbose_name} {row.pk}: {error}\nNothing was copied."
                ) from error


class Command(BaseCommand):
    help = "Copies everything from another database into the one HoardStuff is set up with, which has to be empty."

    def add_arguments(self, parser):
        parser.add_argument(
            "address", nargs="?", default="",
            help="The database to copy from, such as postgres://user:password@host/name. "
            "Without it, the SQLite database in the data folder.",
        )  # fmt: skip

    def handle(self, *args, address, **options):
        try:
            _connect(address)
        except env.ConfigError as error:
            raise CommandError("Write the address like postgres://… or mariadb://user:password@host/name.") from error
        try:
            old, new = connections[OLD], connections[NEW]
            executor = MigrationExecutor(old)
            if executor.migration_plan(executor.loader.graph.leaf_nodes()):
                raise CommandError(
                    "The old database is from another version. Start HoardStuff with it once, then stop it."
                )
            call_command("migrate", database=NEW, interactive=False, verbosity=0)
            if User.objects.using(NEW).exists():
                raise CommandError("The new database already has accounts in it. It has to be empty.")
            models = [model for model in apps.get_models(include_auto_created=True) if model._meta.managed]
            # In one go, so that it either all arrives or nothing does. The old one's copy is held still meanwhile.
            with (
                _dates_as_they_were(models), new.constraint_checks_disabled(),
                transaction.atomic(using=OLD), transaction.atomic(using=NEW),
            ):  # fmt: skip
                self._copy(models)
                new.check_constraints()
            for sql in new.ops.sequence_reset_sql(no_style(), models):
                with new.cursor() as cursor:
                    cursor.execute(sql)
        finally:
            connections[OLD].close()
            del connections[OLD], connections.settings[OLD]
        if gone := keeping.missing():
            self.stdout.write(
                f"{gone} of the files that people added aren't in the data folder. Bring along the data folder that "
                "belongs to the old database."
            )
        self.stdout.write("Everything is copied. The old database is as it was: keep it until you have looked around.")

    def _copy(self, models) -> None:
        for model in models:  # what setting it up put there, such as the built-in types
            model._base_manager.using(NEW).all().delete()
        for model in models:
            rows = model._base_manager.using(OLD).order_by("pk")
            for some in batched(rows.iterator(AT_A_TIME), AT_A_TIME, strict=False):
                _insert(model, some)
            there, here = rows.count(), model._base_manager.using(NEW).count()
            if there != here:
                raise CommandError(
                    f"Only {here} of {there} {model._meta.verbose_name_plural} arrived. Nothing was copied."
                )
            if here and model.__module__.startswith("hoardstuff."):
                self.stdout.write(f"{here:>9,} {model._meta.verbose_name_plural}")
