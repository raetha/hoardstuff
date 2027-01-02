import getpass

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from hoardstuff.backups import Failed, every, folder
from hoardstuff.backups.restoring import restore


def _password() -> str:
    return getpass.getpass("Password of the backup: ")


class Command(BaseCommand):
    help = "Puts a backup back in the place of everything here, while HoardStuff is stopped."

    def add_arguments(self, parser):
        parser.add_argument("name", nargs="?", help="Which one, or a downloaded file in the backup folder.")
        parser.add_argument(
            "--discard-present", action="store_true",
            help="With PostgreSQL or MariaDB: don't back up what is in the database now first.",
        )  # fmt: skip

        parser.add_argument(
            "--even-if-changed", action="store_true",
            help="Also use a backup that is damaged, or that somebody changed since it was made.",
        )  # fmt: skip

        parser.add_argument(
            "--unsigned-plugins-too", action="store_true",
            help="Also bring back plugins that the marketplace didn't sign. They hold code that nobody checked.",
        )  # fmt: skip

    def handle(self, *args, name, discard_present, even_if_changed, unsigned_plugins_too, **options):
        if not name:
            for backup in every():
                made = f"{timezone.localtime(backup.made):%Y-%m-%d %H:%M}"
                self.stdout.write(f"{backup.name}  {made}, {backup.things:,} things, made {backup.why}")
            self.stdout.write("Say which one to put back, such as: restore hoardstuff-2027-01-31-030000")
            self.stdout.write(f"They are in {folder()}.")
            return
        try:
            aside = restore(
                name, self.stdout.write,
                keep_present=not discard_present, changed_too=even_if_changed, code_too=unsigned_plugins_too,
                ask=_password,
            )  # fmt: skip
        except Failed as error:
            raise CommandError(str(error)) from error
        self.stdout.write(
            f"Done. Start HoardStuff again. What was here before is in {aside}: delete it once all is well."
        )
