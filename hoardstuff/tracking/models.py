from django.conf import settings
from django.db import models

from hoardstuff.plugins import Record, Status

# What people say for each status, by the lookup of a collection's type. No words means it doesn't apply.
WORDS = {
    "books": {"wanted": "Want to read", "reading": "Reading", "read": "Read", "stopped": "Gave up"},
    "screen": {"wanted": "Want to watch", "reading": "Watching", "read": "Watched", "stopped": "Gave up"},
    "boardgames": {"wanted": "Want to play", "read": "Played"},
}


class Personal(models.Model):
    """What one person makes of one thing. Only they see it, whoever the thing is shared with."""

    item = models.ForeignKey("inventory.Item", models.CASCADE, related_name="personal")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="personal")
    status = models.CharField(max_length=8, blank=True, choices=[(s.value, s.value.title()) for s in Status])
    rating = models.DecimalField(max_digits=3, decimal_places=2, null=True, blank=True)  # out of 5
    review = models.TextField(blank=True)
    reads = models.JSONField(default=list, blank=True)  # [{"started": "2026-01-31", "finished": …}], oldest first
    times = models.PositiveSmallIntegerField(default=0)  # how often in all, also when the dates aren't known
    pages_read = models.PositiveIntegerField(null=True, blank=True)
    seconds_heard = models.PositiveIntegerField(null=True, blank=True)
    changed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["item", "user"], name="one_personal_each")]

    def take(self, record: Record) -> bool:
        """Takes over what a tracker knows, and says whether it knew anything. What it doesn't say stays."""
        reads = [
            {name: day.isoformat() for name, day in (("started", read.started), ("finished", read.finished)) if day}
            for read in record.reads
        ]
        known = {
            "status": record.status and record.status.value, "rating": record.rating, "review": record.review,
            "reads": sorted(filter(None, reads), key=lambda read: read.get("finished") or "9999"),
            "times": min(max(record.read_count, sum("finished" in read for read in reads)), 32767),
            "pages_read": record.pages_read, "seconds_heard": record.seconds_heard,
        }  # fmt: skip
        known = {name: value for name, value in known.items() if value}
        for name, value in known.items():
            setattr(self, name, value)
        return bool(known)

    @property
    def status_name(self) -> str:
        return WORDS.get(self.item.collection.type.lookup, {}).get(self.status, "")

    @property
    def last_read(self) -> dict:
        return self.reads[-1] if self.reads else {}

    @property
    def progress(self) -> str:
        if self.status != Status.READING:
            return ""
        if self.seconds_heard:
            minutes = self.seconds_heard // 60
            heard = f"{minutes // 60} h {minutes % 60} min"
            return f"{heard} in"
        pages = self.item.data.get("pages")
        if not self.pages_read:
            return ""
        if not pages:
            return f"page {self.pages_read}"
        return f"page {self.pages_read} of {pages} ({min(100, round(self.pages_read / pages * 100))}%)"


class OutsideId(models.Model):
    """The number a thing has at another service, to recognise it there the next time."""

    item = models.ForeignKey("inventory.Item", models.CASCADE, related_name="outside_ids")
    service = models.CharField(max_length=30)  # the key of a plugin
    remote_id = models.CharField(max_length=80)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["item", "service"], name="one_outside_id_each")]
        indexes = [models.Index(fields=["service", "remote_id"])]
