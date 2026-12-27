"""Looks at pictures in the background: the new ones, and after an update that brings another model or other words,
all of them again. Keywords stay as they are until their picture had its turn."""

import logging
import time

from django.core.files.storage import default_storage
from django.db.models import Q
from PIL import Image

from hoardstuff import jobs
from hoardstuff.inventory import covers
from hoardstuff.inventory.models import HERE, Picture
from hoardstuff.plugins import running

from . import fetching, keeping, lookups, on, phrases, words_for
from .models import FINE, Look

log = logging.getLogger(__name__)
DOWNLOADING = 5 * 60  # seconds at a time. That takes the machine little work
AT_A_TIME = 30  # seconds. Other jobs wait for this one, and a small machine has more to do
JUDGED_AT_ONCE = 200
LOOKED_AT_ONCE = 8


def pictures():
    """Those of things people have, in the types that get keywords."""
    fitting = Q(item__collection__type__builtin=False) | Q(item__collection__type__lookup__in=lookups())
    here = {f"item__{name}": value for name, value in HERE.items()}
    return keeping.telling().filter(fitting, item__collection__binned_at=None, **here)


def waiting():
    return pictures().exclude(look__model=fetching.chosen().name)


@jobs.every(minutes=1)
def recognize_pictures() -> None:
    if not on():
        return
    file = fetching.fetch(time.monotonic() + DOWNLOADING)
    until = time.monotonic() + AT_A_TIME
    if file and waiting().exists():
        _look(file, until)
    _judge(until)
    if not phrases.on():
        fetching.forget_reader()
    elif file:
        fetching.fetch(time.monotonic() + DOWNLOADING, fetching.reader())


def _open(picture) -> Image.Image | None:
    try:
        with default_storage.open(covers.path(picture.medium)) as stored, Image.open(stored) as found:
            return found.convert("RGB")
    except (OSError, ValueError) as error:  # its file is gone or damaged
        log.info("could not look at %s: %s", picture.name, error)
        return None


def _look(file, until: float) -> None:
    from hoardstuff.numbers import np

    sight, name, file = running.sight().feature, fetching.chosen().name, fetching.opened(file)
    side = sight.side(file)
    while time.monotonic() < until and (some := list(waiting().order_by("-pk")[:LOOKED_AT_ONCE])):
        opened = {picture.pk: found for picture in some if (found := _open(picture))}
        # It sees each as a square, as it was taught to.
        squares = [np.asarray(one.resize((side, side), Image.Resampling.BILINEAR)) for one in opened.values()]
        kept = np.rint(sight.look(file, np.stack(squares)) * FINE).astype("<i2") if opened else []
        found = {pk: one.tobytes() for pk, one in zip(opened, kept, strict=True)}
        there = set(Picture.objects.filter(pk__in=[one.pk for one in some]).values_list("pk", flat=True))
        for picture in some:
            if picture.pk in there:  # it may have been removed meanwhile
                Look.objects.update_or_create(
                    picture_id=picture.pk,
                    defaults={"model": name, "numbers": found.get(picture.pk, b""), "judged": ""},
                )


def _judge(until: float) -> None:
    """Works out the words for what was looked at, and puts them with the things."""
    name = fetching.chosen().name
    rows = Look.objects.filter(picture__in=pictures(), model=name).select_related("picture__item__collection__type")
    if not rows.exists():
        return
    from hoardstuff.numbers import np

    sight = running.sight().feature
    now = sight.version(name)
    while time.monotonic() < until and (some := list(rows.exclude(judged=now)[:JUDGED_AT_ONCE])):
        for look in some:
            allowed = words_for(look.picture.item.collection.type)
            numbers = np.frombuffer(look.numbers, "<i2").astype("f4") / FINE
            look.words, look.judged = sight.judge(name, numbers, allowed) if len(numbers) else [], now
        Look.objects.bulk_update(some, ["words", "judged"])
        keeping.settle({look.picture.item_id for look in some})
