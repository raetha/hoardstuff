"""What a part of HoardStuff that downloads something needs from the machine, to show before someone turns it on.

As much as possible follows from the size of the download itself. What can only be measured stands here, in one place,
and scripts/check_needs.py measures it again before a release. What people see is rounded up."""

import math
import shutil
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache
from django.utils.formats import number_format
from django.utils.translation import gettext as _

from hoardstuff.lookup.http import getting, user_agent

MB = 1_000_000
SPARE = 200 * MB  # of the disk that has to stay free. A full one is trouble for the database
KNOWN_FOR = 24 * 60 * 60  # seconds that a size is remembered
ASKED_FOR = 60 * 60  # and that it couldn't be had

# Measured: of what is downloaded, how much stays on the disk, and the memory on top of that while it is used.
MODEL_KEPT, MODEL_WORKS = 0.255, 100 * MB
# The list that cards are recognized by, for each byte of its download. It was 8.4 MB in December 2026.
CARDS, CARDS_KEPT, CARDS_MEMORY = 15 * MB, 1.75, 13


@dataclass(frozen=True)
class Needs:
    """In bytes."""

    download: int
    during: int  # room on the disk until it is ready
    kept: int
    memory: int  # while it is used

    @property
    def said(self) -> dict[str, str]:
        return {name: size(getattr(self, name)) for name in ("download", "during", "kept", "memory")}

    def fits(self, there: int = 0) -> bool:
        """Whether the disk has room, when so much of it was downloaded already."""
        return room() + there >= self.during


def room() -> int:
    return shutil.disk_usage(settings.DATA_DIR).free


def size(count: float, *, up: bool = True) -> str:
    """A number of bytes in two digits, never less than it is. What is there is told the other way, never more."""
    way = math.ceil if up else math.floor
    count = max(count, 0) / MB
    step = 10 ** max(math.floor(math.log10(count)) - 1, 0) if count >= 1 else 1
    count = way(count / step) * step
    if count < 1000:
        return _("%(size)s MB") % {"size": count}
    return _("%(size)s GB") % {"size": number_format(count / 1000, 1 if count < 10_000 and count % 1000 else 0)}


def model(download: int, resting: int = 0) -> Needs:
    """Of a model that looks at pictures or reads words. What is *resting* stays on the disk while it works."""
    kept = round(download * MODEL_KEPT)
    return Needs(download, download + kept + SPARE, kept, kept - resting + MODEL_WORKS)


def cards(download: int) -> Needs:
    kept = round(download * CARDS_KEPT)
    return Needs(download, kept + SPARE, kept, download * CARDS_MEMORY)


def size_of(url: str) -> int | None:
    """How large a file on another server is just now, as that says itself. None when it doesn't."""
    key = f"size-of:{url}"
    if (known := cache.get(key)) is None:
        try:
            with getting(url, {"User-Agent": user_agent()}, (3, 3)) as answer:
                said = answer.headers.get("Content-Length", "") if answer.status_code == 200 else ""
                known = int(said) if said.isdecimal() and len(said) < 13 else 0
        except requests.RequestException:
            known = 0
        cache.set(key, known, KNOWN_FOR if known else ASKED_FOR)
    return known or None
