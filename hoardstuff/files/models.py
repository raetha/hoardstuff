from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from hoardstuff.together import Model

from .reading import KINDS


class StoredFile(Model):
    """A file in the data folder, for as long as something has it: see keeping.py. Its content never changes."""

    name = models.CharField(max_length=45, unique=True)  # what it is called there
    sha256 = models.CharField(max_length=64)
    size = models.PositiveBigIntegerField()
    kind = models.CharField(max_length=5)  # one of reading.KINDS
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, related_name="+")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["added_by", "sha256"])]


class KeptAttachments(models.Manager):
    """Without what someone removed, which waits for a while in case they want it back."""

    def get_queryset(self):
        return super().get_queryset().filter(dropped_at=None)


class Attachment(Model):
    """A file with one thing. Several can have the same file, such as one receipt for five games."""

    class What(models.TextChoices):
        RECEIPT = "receipt", _("Receipt")
        RULES = "rules", _("Rules or manual")
        WARRANTY = "warranty", _("Warranty")
        VALUE = "value", _("Appraisal or certificate")
        OTHER = "other", _("Something else")

    item = models.ForeignKey("inventory.Item", models.CASCADE, related_name="attachments")
    file = models.ForeignKey(StoredFile, models.CASCADE, related_name="attachments")
    what = models.CharField(max_length=8, choices=What)
    title = models.CharField(max_length=120)  # the name it came with
    # Shown to everyone who sees the thing in its collection. If not, only to those whom private.knows() names.
    shared = models.BooleanField(default=False)
    added_at = models.DateTimeField(auto_now_add=True)
    dropped_at = models.DateTimeField(null=True, db_index=True)  # removed, but it can still come back

    objects = KeptAttachments()
    everything = models.Manager()

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["item", "file"], name="one_attachment_each")]

    def __str__(self):
        return self.title

    @property
    def href(self) -> str:
        return reverse("file", args=[self.item_id, self.pk, self.file.kind])

    @property
    def kind_name(self) -> str:
        return KINDS[self.file.kind].name
