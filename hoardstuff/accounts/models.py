import hashlib

from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models
from django.utils.translation import gettext_lazy as _

from hoardstuff.together import Model


class CaseInsensitiveUserManager(UserManager):
    """Usernames are kept in lower case, so signing in works however they are typed."""

    @classmethod
    def normalize_email(cls, email):
        return (email or "").strip().lower() or None

    def get_by_natural_key(self, username):
        return super().get_by_natural_key((username or "").lower())

    def to_pick(self, person):
        """Whom this person can choose by name: who signs in here, and who doesn't but is in a family with them."""
        near = self.filter(looked_after=True, group_memberships__group__people__user=person).order_by()
        return self.filter(models.Q(is_active=True) | models.Q(pk__in=near.values("pk")))


class User(AbstractUser, Model):
    class Theme(models.TextChoices):
        """The two that are always there, with their colours in app.css. The others are packages."""

        HOARDSTUFF = "hoardstuff", "HoardStuff"
        CONTRAST = "contrast", _("High contrast")

    class Mode(models.TextChoices):
        AUTO = "auto", _("Same as my device")
        LIGHT = "light", _("Light")
        DARK = "dark", _("Dark")

    first_name = None
    last_name = None
    name = models.CharField(_("name"), max_length=80, help_text=_("What other people on this server see."))
    # Or the key of a package. branding.look says what someone sees.
    theme = models.CharField(max_length=60, default=Theme.HOARDSTUFF)
    mode = models.CharField(max_length=5, choices=Mode, default=Mode.AUTO)
    # Empty is the server's. languages.of says what someone sees.
    language = models.CharField(max_length=20, blank=True, default="")
    # Empty means the server's own (clock.py).
    time_zone = models.CharField(max_length=60, blank=True, default="")
    hours = models.CharField(max_length=2, blank=True, default="")
    # How they arranged their first page (inventory/home_views.py). Empty until they do.
    home = models.JSONField(default=dict, blank=True, editable=False)
    # Only ever an address that proved to be theirs, since a password can be reset through it. It is written by
    # addresses.confirm. One that still waits for that is in new_email, where several people can have the same.
    email = models.EmailField("email address", unique=True, null=True, blank=True, editable=False)
    # Every account has one of the two. Older ones are asked for it (AddressMiddleware).
    new_email = models.EmailField("email address", default="", editable=False)
    # The authenticator app's key, and the time step of the last code used, since each works once.
    totp_secret = models.CharField(max_length=32, blank=True, default="", editable=False)
    totp_step = models.BigIntegerField(default=0, editable=False)

    # Someone in a family who doesn't sign in, such as a small child. Then is_active is off, and there is neither a
    # password nor an address (groups/looking_after.py).
    looked_after = models.BooleanField(default=False, editable=False)

    objects = CaseInsensitiveUserManager()
    REQUIRED_FIELDS = ["name", "new_email"]  # what createsuperuser asks for

    def save(self, *args, **kwargs):
        self.username = self.username.lower()
        self.email = User.objects.normalize_email(self.email)
        self.new_email = User.objects.normalize_email(self.new_email) or ""
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name or self.username

    def get_short_name(self):
        return str(self)

    def get_full_name(self):
        return str(self)

    @property
    def initial(self) -> str:
        return str(self)[:1].upper()

    @property
    def invited(self) -> bool:
        """Whether someone made this account for them, and they haven't been in it yet."""
        return self.last_login is None and not self.has_usable_password()

    @property
    def has_address(self) -> bool:
        """Whether they gave one, confirmed or not: a server that can't send email can't confirm any."""
        return bool(self.email or self.new_email)

    @property
    def reachable_at(self) -> str:
        """Where a link that opens this account may be sent, if anywhere. An address that someone typed for
        themselves could have a mistake in it, and be a stranger's. An invitation has to start somewhere."""
        return self.email or (self.new_email if self.invited else "")

    @property
    def two_step(self) -> bool:
        """Whether a password alone isn't enough to sign in."""
        return bool(self.totp_secret) or self.passkeys.exists()


# What someone chooses for themselves and takes along in an export (exporting/gather.py).
PREFERENCES = ("theme", "mode", "language", "time_zone", "hours")


class RecoveryCode(Model):
    """Signs someone in once when they don't have their phone. Only a hash is kept."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="recovery_codes")
    digest = models.CharField(max_length=64)


class Passkey(Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="passkeys")
    name = models.CharField(max_length=60)
    # The browser's name for the passkey. MariaDB can't index one this long, so its hash is unique.
    credential = models.TextField()
    digest = models.CharField(max_length=64, unique=True)
    public_key = models.BinaryField()
    sign_count = models.BigIntegerField(default=0)
    handle = models.CharField(max_length=64)
    site = models.CharField(max_length=255)
    created = models.DateTimeField(auto_now_add=True)
    last_used = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created", "pk"]

    @staticmethod
    def digest_of(credential: str) -> str:
        return hashlib.sha256(credential.encode()).hexdigest()

    def __str__(self):
        return self.name


class Device(Model):
    """A browser someone is signed in with. Deleting it signs that browser out."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="devices")
    token = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=60)
    address = models.CharField(max_length=45, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField()

    class Meta:
        ordering = ["-last_seen", "-pk"]

    def __str__(self):
        return self.name
