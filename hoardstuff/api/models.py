from django.conf import settings
from django.db import models
from django.utils import timezone

from hoardstuff.together import Model


class Token(Model):
    """Lets a program in as the person who made it. Only a hash of it is kept, so nobody can read it back."""

    LONGEST = 60

    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="tokens")
    name = models.CharField(max_length=LONGEST)  # what it is for, in the person's words
    digest = models.CharField(max_length=64, unique=True)
    changes = models.BooleanField(default=False)  # whether it may change things, or only look
    # Whoever made it came from a service that asks for the second step itself: see two_step.must_add.
    both_steps = models.BooleanField(default=False, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    ends_on = models.DateField(null=True, blank=True)  # the last day it works. Empty is until it is removed
    last_used = models.DateTimeField(null=True, blank=True)
    address = models.CharField(max_length=45, blank=True)  # where it was last used from

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.name

    @property
    def over(self) -> bool:
        return self.ends_on is not None and self.ends_on < timezone.localdate()
