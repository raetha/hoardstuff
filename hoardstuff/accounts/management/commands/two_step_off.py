"""For the only person who runs a server, when they lost both their phone and their recovery codes."""

from django.core.management.base import BaseCommand, CommandError

from hoardstuff.accounts import two_step
from hoardstuff.accounts.models import User


class Command(BaseCommand):
    help = "Turns off two-step sign-in for one person, so that their password is enough again."

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, *args, username, **options):
        user = User.objects.filter(username=username.lower()).first()
        if user is None:
            raise CommandError(f"Nobody here has the username {username}.")
        two_step.turn_off(user)
        self.stdout.write(f"{user} can sign in with just their password now.")
