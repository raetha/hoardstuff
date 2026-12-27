from django.db import models

from hoardstuff.together import Model


class Job(Model):
    """When a job runs next, and how its last run went."""

    name = models.CharField(max_length=60, primary_key=True)
    due_at = models.DateTimeField()
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    problem = models.CharField(max_length=100, blank=True)
