from django.conf import settings
from django.db import models
from django.db.models import Q


class Connection(models.Model):
    """One person's or one family's key or account for a service. The server's own are in siteconfig."""

    service = models.CharField(max_length=30)  # a key of connections.SERVICES
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, null=True, related_name="connections")
    family = models.ForeignKey("groups.Group", models.CASCADE, null=True, related_name="connections")
    # Kept as it is, like an authenticator's key: see "Signing in" in docs/architecture.md. Never shown again.
    secret = models.TextField(blank=True)
    settings = models.JSONField(default=dict)  # what its holder chose
    state = models.JSONField(default=dict)  # what the service's own code remembers, such as when it last ran
    changed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["service", "user"], name="one_connection_each"),
            models.UniqueConstraint(fields=["service", "family"], name="one_connection_per_family"),
            models.CheckConstraint(
                condition=Q(user__isnull=False, family__isnull=True) | Q(user__isnull=True, family__isnull=False),
                name="connection_has_one_holder",
            ),
        ]
