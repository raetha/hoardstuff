"""Where people are signed in, so they can see it and end one.

The session holds a random token that names its Device. Every request checks that the Device is
still there, so deleting one signs that browser out, whichever way sessions are stored.
"""

import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.management import call_command
from django.utils import timezone
from django.utils.translation import gettext as _

from hoardstuff.jobs import every

from .models import Device

TOKEN = "device"
SEEN_EVERY = timedelta(minutes=5)

BROWSERS = (
    ("Edg", "Edge"),
    ("OPR/", "Opera"),
    ("SamsungBrowser/", "Samsung Internet"),  # not shown
    ("Firefox/|FxiOS/", "Firefox"),
    ("Chrome/|CriOS/", "Chrome"),
    ("Safari/", "Safari"),
)
SYSTEMS = (
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Android", "Android"),
    ("Windows", "Windows"),
    ("CrOS", "Chromebook"),
    ("Mac OS X", "Mac"),  # not shown
    ("Linux", "Linux"),
)


def describe(agent: str) -> str:
    """A name people recognise, such as "Firefox on Windows", from what the browser says it is."""
    browser, system = (
        next((name for pattern, name in known if re.search(pattern, agent)), "") for known in (BROWSERS, SYSTEMS)
    )
    return " on ".join(filter(None, (browser, system))) or _("Unknown browser")


def _about(request) -> dict:
    return {
        "name": describe(request.META.get("HTTP_USER_AGENT", "")),
        "address": request.META.get("REMOTE_ADDR", "")[:45],
        "last_seen": timezone.now(),
    }


def _oldest():
    return timezone.now() - timedelta(seconds=settings.SESSION_COOKIE_AGE)


def current(user):
    """The person's devices whose sessions haven't run out."""
    return user.devices.filter(last_seen__gt=_oldest())


def begin(request, user) -> None:
    """Called on every sign-in. Signing in again in the same browser replaces its entry."""
    Device.objects.filter(token=request.session.get(TOKEN, "")).delete()
    user.devices.filter(last_seen__lte=_oldest()).delete()
    request.session[TOKEN] = secrets.token_urlsafe(24)
    Device.objects.create(user=user, token=request.session[TOKEN], **_about(request))


def end(request) -> None:
    """Called on signing out."""
    Device.objects.filter(token=request.session.get(TOKEN, "")).delete()


def end_others(request) -> int:
    return request.user.devices.exclude(token=request.session[TOKEN]).delete()[0]


def still_signed_in(request) -> bool:
    device = Device.objects.filter(token=request.session.get(TOKEN, ""), user=request.user).first()
    if device is None:
        return False
    if timezone.now() - device.last_seen > SEEN_EVERY:
        # An update, not a save, which would bring back a device ended a moment ago.
        Device.objects.filter(pk=device.pk).update(**_about(request))
        # The session lasts as long from now, so `current` knows when it runs out.
        request.session.modified = True
    return True


@every(minutes=24 * 60)
def clear_sessions() -> None:
    call_command("clearsessions")
