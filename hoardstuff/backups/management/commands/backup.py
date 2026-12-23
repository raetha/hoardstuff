from django.core.management.base import BaseCommand, CommandError

from hoardstuff import clock
from hoardstuff.backups import Failed, making


class Command(BaseCommand):
    help = "Makes a backup now, also while HoardStuff runs."

    def add_arguments(self, parser):
        parser.add_argument("--scheduled", action="store_true", help="Say that it was made by the schedule.")

    def handle(self, *args, scheduled, **options):
        clock.set_for(None)  # its name has the time in it
        try:
            made = making.make("by the schedule" if scheduled else "when asked")
        except Failed as error:
            raise CommandError(f"No backup was made: {error}") from error
        if made is None:
            self.stdout.write("A backup is being made already.")
        else:
            self.stdout.write(f"Made {made.name}, with {made.things:,} things.")
