import shutil
import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import models
from django.utils import timezone

from hoardstuff import jobs
from hoardstuff.together import Model

KEPT = timedelta(days=1)


def folder() -> Path:
    return Path(settings.MEDIA_ROOT) / "imports"


class Waiting(Model):
    """Files someone sent, in a folder of their own until they are used."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True

    @property
    def folder(self) -> Path:
        return folder() / self.id.hex

    def keep(self, files) -> None:
        self.folder.mkdir(parents=True)
        for number, file in enumerate(files):
            with (self.folder / str(number)).open("wb") as out:
                for chunk in file.chunks():
                    out.write(chunk)

    def discard(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)
        self.delete()


class Upload(Waiting):
    """Lists from elsewhere, waiting for someone to say what to bring in."""

    collection = models.ForeignKey("inventory.Collection", models.CASCADE, related_name="+")
    names = models.JSONField(default=list)
    columns = models.JSONField(null=True)  # what a spreadsheet's columns mean, once someone has said so

    def contents(self):
        """Each file's name and content, one at a time."""
        for number, name in enumerate(self.names):
            yield name, (self.folder / str(number)).read_bytes()


class Restoring(Waiting):
    """An export that someone brings back, and how far that is. restoring.py does it, in the background."""

    asked = models.JSONField(
        null=True
    )  # {"into": {number in the file: collection or "new"}, "share": bool, "settings": bool}
    made = models.JSONField(default=dict)  # the collections started for it, by their number in the file
    done = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField(default=0)
    tries = models.PositiveSmallIntegerField(default=0)
    beat_at = models.DateTimeField(null=True)  # when it last got further. Long ago means that something stopped it
    outcome = models.JSONField(null=True)  # what came of it, once it is done

    @property
    def path(self) -> Path:
        return self.folder / "0"

    @property
    def under_way(self) -> bool:
        return self.asked is not None and self.outcome is None


@jobs.every(minutes=60)
def clear_uploads() -> None:
    """Files nobody finished with, and those whose person or collection has gone."""
    old = {"created_at__lt": timezone.now() - KEPT}
    under_way = models.Q(asked__isnull=False, outcome__isnull=True)
    for upload in [*Upload.objects.filter(**old), *Restoring.objects.filter(**old).exclude(under_way)]:
        upload.discard()
    if folder().is_dir():
        waiting = {pk.hex for model in (Upload, Restoring) for pk in model.objects.values_list("pk", flat=True)}
        for path in folder().iterdir():
            # A new one is written before it is in the database.
            old = path.stat().st_mtime < (timezone.now() - KEPT).timestamp()
            if old and path.name not in waiting:
                path.unlink() if path.is_file() else shutil.rmtree(path, ignore_errors=True)


class Unfilled(Model):
    """A thing that was just added or came from a list, whose cover and missing details are still to be looked up."""

    MOST_TRIES = 5  # by itself. After that it waits for someone to ask.

    item = models.OneToOneField("inventory.Item", models.CASCADE, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")  # whose keys to use
    tries = models.PositiveSmallIntegerField(default=0)
    not_before = models.DateTimeField(default=timezone.now, db_index=True)
    found = models.JSONField(null=True)  # the lookup result that was picked, when it was added from one

    @property
    def given_up(self) -> bool:
        return self.tries >= self.MOST_TRIES
