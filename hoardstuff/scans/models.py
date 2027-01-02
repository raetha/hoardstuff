from django.conf import settings
from django.db import models

from hoardstuff.together import Model


class Scan(Model):
    """One thing that someone scanned. A photo is here from the moment it was taken, since what is done with it takes
    some pages. It only stays when they choose to keep it."""

    person = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="scans")
    code = models.CharField(max_length=300, blank=True)
    photo = models.CharField(max_length=60, blank=True)  # as Picture.name: see inventory/covers.py
    name = models.CharField(max_length=300, blank=True)  # what a shop calls it, or what it looks like
    wants = models.CharField(max_length=60, blank=True)  # the package of the type that it needs
    asked = models.BooleanField(default=False)  # the administrators for that type, who didn't say no so far
    kept = models.BooleanField(default=False)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-added_at", "-pk"]

    def __str__(self):
        return self.name or self.code
