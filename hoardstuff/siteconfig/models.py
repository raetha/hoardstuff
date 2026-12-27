from django.db import models

from hoardstuff.together import Model


class Setting(Model):
    """A server setting saved from the web page. siteconfig.OPTIONS says which exist."""

    key = models.CharField(max_length=50, primary_key=True)
    value = models.TextField(blank=True)
