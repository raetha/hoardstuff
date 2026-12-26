"""Moves a server to another database: copies everything into the one HoardStuff is set up with now."""

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db.migrations.executor import MigrationExecutor

from hoardstuff import env
from hoardstuff.accounts.models import User
from hoardstuff.files import keeping
from hoardstuff.siteconfig import copying, structure

OLD, NEW = "old", "default"


def _config(address: str) -> dict:
    config = env.database(address, settings.DATA_DIR)
    if config["ENGINE"].endswith("sqlite3") and not config["NAME"].exists():
        raise CommandError(f"There is no SQLite database at {config['NAME']}.")
    now = settings.DATABASES[NEW]
    if all(str(config.get(part, "")) == str(now.get(part, "")) for part in ("ENGINE", "NAME", "HOST", "PORT")):
        raise CommandError(
            "That is the database HoardStuff uses now. Set HOARDSTUFF_DATABASE_URL to the new one first."
        )
    return config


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
            config = _config(address)
        except env.ConfigError as error:
            raise CommandError("Write the address like postgres://… or mariadb://user:password@host/name.") from error
        with copying.known_as(OLD, config) as old:
            try:
                structure.refuse_halfway(old)
            except structure.Halfway as error:
                raise CommandError(str(error)) from None
            executor = MigrationExecutor(old)
            if executor.migration_plan(executor.loader.graph.leaf_nodes()):
                raise CommandError(
                    "The old database is from another version. Start HoardStuff with it once, then stop it."
                )
            call_command("migrate", database=NEW, interactive=False, verbosity=0)
            if User.objects.using(NEW).exists():
                raise CommandError("The new database already has accounts in it. It has to be empty.")
            try:
                copying.everything(OLD, NEW, self.stdout.write)
            except copying.Failed as error:
                raise CommandError(str(error)) from error
        if gone := keeping.missing():
            self.stdout.write(
                f"{gone} of the files that people added aren't in the data folder. Bring along the data folder that "
                "belongs to the old database."
            )
        self.stdout.write("Everything is copied. The old database is as it was: keep it until you have looked around.")
