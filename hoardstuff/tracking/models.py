from django.conf import settings
from django.db import models
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import Record, Status

# What people say for each status, by the lookup of a collection's type. No words means it doesn't apply.
WORDS = {
    "books": {
        "wanted": gettext_lazy("Want to read"),
        "reading": gettext_lazy("Reading"),
        "read": gettext_lazy("Read"),
        "stopped": gettext_lazy("Gave up"),
    },
    "comics": {
        "wanted": gettext_lazy("Want to read"),
        "reading": gettext_lazy("Reading"),
        "read": gettext_lazy("Read"),
        "stopped": gettext_lazy("Gave up"),
    },
    "screen": {
        "wanted": gettext_lazy("Want to watch"),
        "reading": gettext_lazy("Watching"),
        "read": gettext_lazy("Watched"),
        "stopped": gettext_lazy("Gave up"),
    },
    "boardgames": {"wanted": gettext_lazy("Want to play"), "read": gettext_lazy("Played")},
    "videogames": {
        "wanted": gettext_lazy("Want to play"),
        "reading": gettext_lazy("Playing"),
        "read": gettext_lazy("Played"),
        "stopped": gettext_lazy("Gave up"),
    },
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
            minutes, length = self.seconds_heard // 60, self.item.data.get("length")
            part = f" ({min(100, round(minutes / length * 100))}%)" if length else ""
            return _("%(hours)s h %(minutes)s min in%(part)s") % {
                "hours": minutes // 60,
                "minutes": minutes % 60,
                "part": part,
            }
        pages = self.item.data.get("pages")
        if not self.pages_read:
            return ""
        if not pages:
            return _("page %(pages_read)s") % {"pages_read": self.pages_read}
        return _("page %(pages_read)s of %(pages)s (%(percent)s%%)") % {
            "pages_read": self.pages_read,
            "pages": pages,
            "percent": min(100, round(self.pages_read / pages * 100)),
        }


class OutsideId(models.Model):
    """The number a thing has at another service, to recognise it there the next time.

    Some services number each person's own list, so it is kept for whoever brought it in."""

    item = models.ForeignKey("inventory.Item", models.CASCADE, related_name="outside_ids")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")
    service = models.CharField(max_length=30)  # the key of a plugin
    remote_id = models.CharField(max_length=80, blank=True)  # empty when the service doesn't know the thing
    synced = models.JSONField(default=dict)  # what both sides said the last time, for syncing.py

    class Meta:
        constraints = [models.UniqueConstraint(fields=["item", "service", "user"], name="one_outside_id_each")]
        indexes = [models.Index(fields=["service", "remote_id"])]


class Link(models.Model):
    """One person's account at a service, and how syncing with it goes. The key or token to get in is in the
    connection. Which collections it is for is in Synced: nothing is asked or sent while there are none."""

    connection = models.OneToOneField("connections.Connection", models.CASCADE, related_name="link")
    name = models.CharField(max_length=120, blank=True)  # the account's, over there
    # The numbers of what was added from there, so that a thing someone takes away here doesn't come back.
    added = models.JSONField(default=list)
    next_at = models.DateTimeField(null=True, db_index=True)  # None without collections, and once it can't get in
    synced_at = models.DateTimeField(null=True)
    problem = models.CharField(max_length=300, blank=True)

    @property
    def active(self):
        """What really syncs, without what was brought in once."""
        return self.synced.filter(done_at=None)

    @property
    def stopped(self) -> bool:
        """Whether it waits for its person to sign in again."""
        return bool(self.problem) and self.next_at is None


class Way(models.TextChoices):
    """The kinds of sync. Whether a service can do both ways is up to its plugin."""

    ONCE = "once"
    IN = "in"
    BOTH = "both"


class Synced(models.Model):
    """A collection that one person keeps in step with their account at a service. Others who share the collection
    don't see that, and can link their own."""

    class Add(models.TextChoices):
        OWNED = "owned", gettext_lazy("What is marked as owned there")
        LISTS = "lists", gettext_lazy("Everything there, except what I only want")
        NONE = "none", gettext_lazy("Nothing. Only keep in step what is here already")

    link = models.ForeignKey(Link, models.CASCADE, related_name="synced")
    collection = models.ForeignKey("inventory.Collection", models.CASCADE, related_name="synced")
    # The folder over there that it is about, for a service that has those. Empty is everything.
    folder = models.CharField(max_length=40, blank=True)
    # Only one collection of a link adds the things of a folder, or those of every folder without one of its own.
    add = models.CharField(max_length=5, choices=Add, default=Add.NONE)
    send = models.BooleanField(default=True)  # both ways, where the service can
    once = models.BooleanField(default=False)  # only this time
    done_at = models.DateTimeField(null=True)  # when that was. From then on it doesn't sync any more

    class Meta:
        constraints = [models.UniqueConstraint(fields=["link", "collection"], name="one_synced_each")]

    @property
    def way(self) -> str:
        return Way.ONCE if self.once else Way.BOTH if self.send else Way.IN
