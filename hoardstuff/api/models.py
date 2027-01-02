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
    works_until = models.DateTimeField(null=True, blank=True)  # only for an app, which then gets another one
    last_used = models.DateTimeField(null=True, blank=True)
    address = models.CharField(max_length=45, blank=True)  # where it was last used from

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.name

    @property
    def over(self) -> bool:
        return self.ends_on is not None and self.ends_on < timezone.localdate()


class Answered(Model):
    """What a program was told when it asked for something to be made, by the Idempotency-Key that it sent along. When
    the answer got lost on the way it asks again, and gets this instead of making a second one. See once.py."""

    LONGEST = 100

    token = models.ForeignKey(Token, models.CASCADE, related_name="answered")
    key = models.CharField(max_length=LONGEST)
    digest = models.CharField(max_length=64)  # of what it asked
    status = models.PositiveSmallIntegerField(default=0)
    answer = models.JSONField(null=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["token", "key"], name="one_answer_each")]


class Grant(Model):
    """What lets one app on one device in, beside the token that it uses just now. An app gets a code first, trades it
    for a token that works for an hour, and then gets a new one each time with its refresh token. See oauth.py."""

    token = models.OneToOneField(Token, models.CASCADE, related_name="grant")
    app = models.CharField(max_length=64)  # the digest of its client_id
    there = models.CharField(max_length=64)  # the same of the address that the code went to
    challenge = models.CharField(max_length=43)
    code = models.CharField(max_length=64, unique=True)
    used = models.BooleanField(default=False)  # whether the code was traded already
    refresh = models.CharField(max_length=64, unique=True, null=True)
    before = models.CharField(max_length=64, blank=True, db_index=True)  # the refresh token that it replaced
    arrived = models.BooleanField(default=False)  # whether the app used what it got last
