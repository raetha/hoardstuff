"""Keeps files in the data folder, and what is known about them in the database.

The same content from the same person is kept once, so a receipt for five games takes its room once. It goes when
the last thing that had it goes. "Files" in docs/architecture.md has the reasons."""

import hashlib
import uuid

from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from hoardstuff import siteconfig
from hoardstuff.inventory import private
from hoardstuff.plugins.files import BadFile

from . import reading
from .models import Attachment, StoredFile

MOST = 20  # files with one thing
MB = 1024 * 1024


def path(name: str) -> str:
    return f"files/{name[:2]}/{name}"


def remove(name: str) -> None:
    default_storage.delete(path(name))


def room() -> int:
    """How many bytes one person's files may take."""
    most = siteconfig.get("files_mb")
    default = siteconfig.OPTIONS["files_mb"].default
    return int(most if most.isascii() and most.isdecimal() and len(most) < 9 else default) * MB


def _used(person) -> int:
    return StoredFile.objects.filter(added_by=person).aggregate(total=Sum("size"))["total"] or 0


def _make_room(person, size: int) -> bool:
    """Whether a file of this size fits. What they removed makes way for it, the oldest first."""
    while _used(person) + size > room():
        kept = Attachment.objects.filter(file__added_by=person).values("file")
        gone = Attachment.everything.filter(file__added_by=person).exclude(file__in=kept).order_by("dropped_at").first()
        if gone is None:
            return False
        Attachment.everything.filter(file=gone.file_id).delete()
    return True


def add(item, upload, *, by, what: str, shared: bool = False) -> Attachment:
    """Keeps an uploaded file with a saved thing, or says in a BadFile why not."""
    kind, content = reading.read(upload)
    digest = hashlib.sha256()
    for chunk in content.chunks():
        digest.update(chunk)
    title, written = reading.title(upload.name, kind), ""
    try:
        with transaction.atomic():
            # Locked, so that let_go() can't take it away meanwhile.
            same = StoredFile.objects.select_for_update().filter(added_by=by, sha256=digest.hexdigest()).first()
            if same is None:
                if not _make_room(by, content.size):
                    raise BadFile(_full())
                name = f"{uuid.uuid4().hex}.{kind}"
                written = path(name)
                default_storage.save(written, content)
                same = StoredFile.objects.create(
                    name=name, sha256=digest.hexdigest(), size=content.size, kind=kind, added_by=by
                )
            return put(item, same, title=title, what=what, shared=shared)
    except BaseException:
        if written:
            default_storage.delete(written)
        raise


def _full() -> str:
    if not room():
        return _("This server doesn't keep files.")
    return _("Your files would take more than the %(most)s MB there is for each person. Remove some first.") % {
        "most": room() // MB
    }


def put(item, file: StoredFile, *, title: str, what: str, shared: bool) -> Attachment:
    """Gives a thing a file that is kept already."""
    if item.attachments.filter(file=file).exists():
        raise BadFile(_("That file is here already."))
    if item.attachments.count() >= MOST:
        raise BadFile(_("A thing can have up to %(most)s files. Remove one first.") % {"most": MOST})
    if before := Attachment.everything.filter(item=item, file=file).first():  # they removed it a while ago
        before.title, before.what, before.shared, before.dropped_at = title, what, shared, None
        before.added_at = timezone.now()
        before.save()
        return before
    return Attachment.objects.create(item=item, file=file, title=title, what=what, shared=shared)


def drop(one: Attachment) -> None:
    """Removes a file from a thing. It can come back for as long as a picture can: see history.py."""
    one.dropped_at = timezone.now()
    one.save(update_fields=["dropped_at"])


def bring_back(item, number: int) -> bool:
    """False when it is gone for good, or when the thing has as many as fit by now."""
    if item.attachments.count() >= MOST:
        return False
    return bool(Attachment.everything.filter(pk=number, item=item).update(dropped_at=None))


def copy_all(item, other) -> None:
    """Gives a new thing the files of the one it was taken from."""
    for one in other.attachments.all():
        Attachment.objects.create(item=item, file_id=one.file_id, title=one.title, what=one.what, shared=one.shared)


def let_go(number: int, using: str) -> None:
    """Deletes a file that nothing has any more. Runs by itself when an Attachment is deleted: see apps.py."""
    with transaction.atomic(using=using):
        file = StoredFile.objects.using(using).select_for_update().filter(pk=number).first()
        if file and not Attachment.everything.using(using).filter(file=file).exists():
            file.delete()


def seen_by(user, item) -> list[Attachment]:
    """The files of a thing in a collection that *user* sees, as far as they may know of them."""
    found = item.attachments.select_related("file")
    return list(found if private.knows(item, user) else found.filter(shared=True))


def missing() -> int:
    """How many files the database knows of that aren't in the data folder."""
    names = StoredFile.objects.values_list("name", flat=True)
    return sum(not default_storage.exists(path(name)) for name in names.iterator())
