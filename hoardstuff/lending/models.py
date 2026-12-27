from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from hoardstuff.inventory.models import Item
from hoardstuff.together import Model


class Loan(Model):
    """A thing that someone else has for a while. It stays in its collection and keeps its place, which is where it
    goes back to. Who may know about a loan is in loans.py."""

    LONGEST_NAME, LONGEST_NOTE = 80, 300

    item = models.ForeignKey(Item, models.CASCADE, related_name="loans")
    # Someone with an account here, or else the name of someone without one.
    borrower = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, null=True, related_name="borrowed")
    name = models.CharField(max_length=LONGEST_NAME, blank=True)
    copies = models.PositiveSmallIntegerField(default=1)
    lent_on = models.DateField(default=timezone.localdate)
    due_on = models.DateField(null=True, blank=True)
    returned_on = models.DateField(null=True, blank=True, db_index=True)  # empty while it is out
    # The day it was due when an email last said that it soon is, or that it is late. Another day gets new emails.
    soon_for = models.DateField(null=True, editable=False)
    late_for = models.DateField(null=True, editable=False)
    note = models.CharField(max_length=LONGEST_NOTE, blank=True)  # the borrower doesn't see this

    class Meta:
        ordering = ["-lent_on", "-pk"]

    @property
    def who(self) -> str:
        return str(self.borrower or self.name)

    @property
    def late(self) -> int:
        """How many days ago it should have been back."""
        if self.returned_on or not self.due_on:
            return 0
        return max(0, (timezone.localdate() - self.due_on).days)


class BorrowRequest(Model):
    """Someone asks to borrow a thing. An answer stays until they have seen it."""

    class Answer(models.TextChoices):
        YES = "yes", _("Yes")
        NO = "no", _("No")

    item = models.ForeignKey(Item, models.CASCADE, related_name="borrow_requests")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="borrow_requests")
    message = models.CharField(max_length=300, blank=True)
    asked_at = models.DateTimeField(default=timezone.now)
    answer = models.CharField(max_length=3, choices=Answer, blank=True)  # empty while it waits
    answered_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.SET_NULL, null=True, related_name="+")
    reply = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["asked_at", "pk"]
        constraints = [models.UniqueConstraint(fields=["item", "user"], name="one_borrow_request_each")]
