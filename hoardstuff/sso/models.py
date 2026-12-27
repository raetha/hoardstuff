import hashlib

from django.conf import settings
from django.db import models

from hoardstuff.together import Model


class Identity(Model):
    """Someone's account at another service, which signs them in here."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="identities")
    issuer = models.CharField(max_length=500)
    # What identifies the person there: the issuer and its own, unchanging name for them. Capitals count in it,
    # which MariaDB wouldn't see, so the hash of both is what is looked up.
    digest = models.CharField(max_length=64, unique=True)
    label = models.CharField(max_length=254, blank=True)  # so that people recognise it
    created = models.DateTimeField(auto_now_add=True)
    last_used = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created", "pk"]

    @staticmethod
    def digest_of(issuer: str, subject: str) -> str:
        return hashlib.sha256(f"{issuer}\n{subject}".encode()).hexdigest()

    def __str__(self):
        return self.label or self.issuer
