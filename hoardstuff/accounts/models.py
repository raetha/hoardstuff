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
        AUTO = "auto", "Same as my device"
        LIGHT = "light", "Light"
        DARK = "dark", "Dark"

    first_name = None
    last_name = None
    name = models.CharField("name", max_length=80, help_text="What other people on this server see.")
    theme = models.CharField(max_length=5, choices=Theme, default=Theme.AUTO)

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
