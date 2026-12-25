import json
import sys
from pathlib import Path

from django.core.management.base import BaseCommand

from hoardstuff import clock, languages
from hoardstuff.backups import asking


class Command(BaseCommand):
    help = "Makes a backup ready to be put back. HoardStuff runs this itself, for its Backups page."

    def handle(self, *args, **options):
        clock.set_for(None)
        asked = json.load(sys.stdin)
        with languages.translation.override(languages.default()):
            asking.prepare(Path(asked["source"]), asked["password"])
