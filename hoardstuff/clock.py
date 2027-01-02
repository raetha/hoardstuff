"""Which day and time it is for someone: their own time zone and clock, or the server's.

Use the filter `moment` for a day with a time. A day alone is `|date`, which knows the time zone too, and the
function `day` is for one kept as text, such as in a field of a type."""

import os
from datetime import date
from itertools import groupby
from zoneinfo import ZoneInfo, available_timezones

from asgiref.local import Local
from django import template
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

register = template.Library()  # settings.py makes its filters known to every template

AREAS = (
    "Africa", "America", "Antarctica", "Arctic", "Asia", "Atlantic", "Australia", "Europe", "Indian", "Pacific",
)  # fmt: skip
KNOWN = available_timezones()
DEFAULT_ZONE = os.environ.get("TZ") if os.environ.get("TZ") in KNOWN else "UTC"
HOURS = (("24", _("24 hours, such as 18:30")), ("12", _("12 hours, such as 6:30 PM")))
FORMATS = {"24": "H:i", "12": "g:i A"}

_now = Local()


def _zones() -> tuple:
    """The places, by area. Names without one, such as EST5EDT, are for old programs."""
    places = {name for name in KNOWN if name.split("/")[0] in AREAS and "/" in name}
    return tuple((name, name.replace("_", " ")) for name in ["UTC", *sorted(places | {DEFAULT_ZONE} - {"UTC"})])


ZONES = _zones()


def by_area(zones) -> list[tuple[str, list]]:
    """For a list to pick from, with each area as a group: typing the start of a city's name then finds it."""
    found = []
    for area, some in groupby(zones, lambda zone: zone[1].partition("/")[0] if "/" in zone[1] else ""):
        found.append((area, [(name, label.partition("/")[2] or label) for name, label in some]))
    return found


def _of(person, current=None) -> tuple[str, str]:
    """The time zone and clock of a person, or of the server for None."""
    from hoardstuff import siteconfig

    own = (getattr(person, "time_zone", ""), getattr(person, "hours", ""))
    if not all(own):
        current = current or siteconfig.values()
    zone, hours = own[0] or current["time_zone"], own[1] or current["hours"]
    return zone if zone in KNOWN else DEFAULT_ZONE, hours if hours in FORMATS else "24"


def set_for(person, current=None) -> None:
    """From here on, days and times in this thread are this person's."""
    zone, _now.hours = _of(person, current)
    timezone.activate(zone)


class ClockMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        set_for(request.user, getattr(request, "siteconfig", None))
        return self.get_response(request)


@register.filter
def moment(value, person=None) -> str:
    """A day and time, for whoever looks at the page or for a person that an email goes to."""
    if not value:
        return ""
    hours = getattr(_now, "hours", "24")
    if person is not None:
        zone, hours = _of(person)
        value = value.astimezone(ZoneInfo(zone))
    else:
        value = timezone.localtime(value)
    return f"{date_format(value, gettext('j F Y'))}, {date_format(value, FORMATS[hours])}"


def day(value) -> str:
    """A day kept as text, such as 2030-05-01, in words. What isn't one, such as from a list, stays as it is."""
    try:
        return date_format(date.fromisoformat(value), gettext("j F Y"))
    except TypeError, ValueError:
        return str(value)
