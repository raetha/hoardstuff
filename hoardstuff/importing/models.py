import shutil
import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import models
from django.utils import timezone

from hoardstuff import jobs

KEPT = timedelta(days=1)


def folder() -> Path:
    return Path(settings.MEDIA_ROOT) / "imports"


class Upload(models.Model):
    """Files someone chose, waiting for them to say what to bring in."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")
    collection = models.ForeignKey("inventory.Collection", models.CASCADE, related_name="+")
    names = models.JSONField(default=list)
    columns = models.JSONField(null=True)  # what a spreadsheet's columns mean, once someone has said so
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def folder(self) -> Path:
        return folder() / self.id.hex

    def keep(self, files) -> None:
        self.folder.mkdir(parents=True)
        for number, file in enumerate(files):
            with (self.folder / str(number)).open("wb") as out:
                for chunk in file.chunks():
                    out.write(chunk)

    def contents(self):
        """Each file's name and content, one at a time."""
        for number, name in enumerate(self.names):
            yield name, (self.folder / str(number)).read_bytes()

    def discard(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)
        self.delete()


@jobs.every(minutes=60)
def clear_uploads() -> None:
    """Files nobody finished with, and those whose person or collection has gone."""
    for upload in Upload.objects.filter(created_at__lt=timezone.now() - KEPT):
        upload.discard()
    if folder().is_dir():
        waiting = {upload.hex for upload in Upload.objects.values_list("pk", flat=True)}
        for path in folder().iterdir():
            # A new one is written before it is in the database.
            old = path.stat().st_mtime < (timezone.now() - KEPT).timestamp()
            if old and path.name not in waiting:
                shutil.rmtree(path, ignore_errors=True)


class Unfilled(models.Model):
    """A thing that came from a list, whose cover and missing details are still to be looked up."""

    item = models.OneToOneField("inventory.Item", models.CASCADE, related_name="+")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")  # whose keys to use
    tries = models.PositiveSmallIntegerField(default=0)
    not_before = models.DateTimeField(default=timezone.now, db_index=True)
