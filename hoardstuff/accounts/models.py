import hashlib

from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models


class CaseInsensitiveUserManager(UserManager):
    """Usernames are kept in lower case, so signing in works however they are typed."""

    @classmethod
    def normalize_email(cls, email):
        return super().normalize_email(email) or ""

    def get_by_natural_key(self, username):
        return super().get_by_natural_key((username or "").lower())


class User(AbstractUser):
    class Theme(models.TextChoices):
        """Their colours are in app.css."""

        HOARDSTUFF = "hoardstuff", "HoardStuff"
        LIBRARY = "library", "Library"
        HARBOUR = "harbour", "Harbour"
        CONTRAST = "contrast", "High contrast"

    class Mode(models.TextChoices):
        AUTO = "auto", "Same as my device"
        LIGHT = "light", "Light"
        DARK = "dark", "Dark"

    first_name = None
    last_name = None
    name = models.CharField("name", max_length=80, help_text="What other people on this server see.")
    theme = models.CharField(max_length=12, choices=Theme, default=Theme.HOARDSTUFF)
    mode = models.CharField(max_length=5, choices=Mode, default=Mode.AUTO)
    # The authenticator app's key, and the time step of the last code used, since each works once.
    totp_secret = models.CharField(max_length=32, blank=True, default="", editable=False)
    totp_step = models.BigIntegerField(default=0, editable=False)

    objects = CaseInsensitiveUserManager()
    REQUIRED_FIELDS = ["name"]

    def save(self, *args, **kwargs):
        self.username = self.username.lower()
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
    def two_step(self) -> bool:
        """Whether a password alone isn't enough to sign in."""
        return bool(self.totp_secret) or self.passkeys.exists()


class RecoveryCode(models.Model):
    """Signs someone in once when they don't have their phone. Only a hash is kept."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="recovery_codes")
    digest = models.CharField(max_length=64)


class Passkey(models.Model):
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


class Device(models.Model):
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
