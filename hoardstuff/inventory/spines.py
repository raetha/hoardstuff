"""Pictures of spines and of the sides of boxes, for the shelf. Each is cut out of a larger picture, or comes from
the thing's source. A thing without one gets a drawn spine: see looks.py."""

import io
import logging
import math
import uuid
from datetime import timedelta

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from django.utils.translation import gettext as _
from PIL import Image

from hoardstuff import connections, jobs, lookup

from . import covers, cropping, history, old_pictures, refresh
from .access import for_a_job
from .models import Item

log = logging.getLogger(__name__)
TALLEST = 800  # pixels: four times the height of the tallest one on a shelf
WIDEST = 0.9  # of its height. Anything wider isn't a side to stand a thing on
AT_A_TIME = 20
AGAIN = timedelta(days=90)  # people add pictures to the sources all the time


def cut(picture: Image.Image, left=0.0, top=0.0, right=100.0, bottom=100.0, *, over=False) -> Image.Image:
    """This part of a picture, in percent, standing up. One that lies is turned so that it reads downwards, as most
    spines do. Turn it *over* when that puts it on its head. Raises BadPicture when it can't be a spine."""
    across, down = picture.width / 100, picture.height / 100
    part = picture.crop((round(left * across), round(top * down), round(right * across), round(bottom * down)))
    _check(*part.size)
    if part.width > part.height:
        part = part.transpose(Image.Transpose.ROTATE_270)
    return part.transpose(Image.Transpose.ROTATE_180) if over else part


def _check(wide: float, high: float) -> None:
    short, long = sorted((wide, high))
    if short < 8 or long < 60:
        raise covers.BadPicture(_("that part is too small"))
    if short > long * WIDEST:
        raise covers.BadPicture(_("a spine is longer than it is wide"))


def guesses(picture: Image.Image) -> list:
    """Where the spine may be in a photo, the likeliest first: four corners each, in percent, in the order
    of cropping.around()."""
    if min(picture.size) < 0.35 * max(picture.size):  # no camera makes such a picture: someone cut it out before
        return [[(0, 0), (100, 0), (100, 100), (0, 100)]]
    from . import edges  # here, because it takes some memory and most people never ask

    return [cropping.around(corners) for corners in edges.find(picture)]


def straighten(picture: Image.Image, corners, *, over=False) -> Image.Image:
    """What is between these four corners, in percent, as if seen straight from the front and standing up. Which way
    is up is as in cut(). The page shows the same: see app.js."""
    corners = cropping.in_pixels(picture, corners)
    if corners is None:
        raise covers.BadPicture(_("the corners have to be at the four corners of the spine"))
    one, two, three, four = (math.dist(corners[i], corners[(i + 1) % 4]) for i in range(4))
    if one + three > two + four:  # the first side has to be an end
        corners = corners[1:] + corners[:1]
    wide, high = sorted(((one + three) / 2, (two + four) / 2))
    _check(wide, high)
    down, right = (sum(corners[i][axis] for i in (2, 3)) - sum(corners[i][axis] for i in (0, 1)) for axis in (1, 0))
    if ((down if abs(down) >= abs(right) else right) < 0) != over:
        corners = corners[2:] + corners[:2]
    return cropping.pull(picture, corners, (round(wide), round(high)))


def read(raw: bytes) -> Image.Image:
    """One that was kept as a spine before, in an export say. That of an LP is only a few pixels wide."""
    picture = covers.read(raw, least=1)
    if picture.width > picture.height * WIDEST:
        raise covers.BadPicture(_("a spine is longer than it is wide"))
    return picture


def keep(item, spine: Image.Image, *, own: bool) -> None:
    """Gives a saved thing this spine in place of the one it has."""
    name, out = f"{uuid.uuid4().hex}.jpg", io.BytesIO()
    small = spine.copy()
    small.thumbnail((TALLEST, TALLEST))
    small.save(out, "JPEG", quality=86, progressive=True)
    default_storage.save(covers.path(name), ContentFile(out.getvalue()))
    _put(item, name, spine.width / spine.height, own)


def drop(item) -> None:
    """Back to a drawn one. The source's stays away then, but may come once someone's own is gone."""
    _put(item, "", 0, own=bool(item.spine) and not item.spine_own)


def stay_drawn(item) -> None:
    """For a saved thing that someone chose to have none for."""
    _put(item, "", 0, own=True)


def copy(item, other) -> None:
    """Gives a saved thing the spine of another one, with a file of its own."""
    if not other.spine:
        return
    name = f"{uuid.uuid4().hex}.jpg"
    try:
        with default_storage.open(covers.path(other.spine)) as stored:
            default_storage.save(covers.path(name), ContentFile(stored.read()))
    except FileNotFoundError:
        return
    _put(item, name, other.spine_ratio, other.spine_own)


def forget(item) -> None:
    """For a thing that turns out to be another edition: the source's spine was of the old one. The caller saves it."""
    item.spine_asked_at = None
    if item.spine and not item.spine_own:
        _replaced(item, state_of(item), None)
        item.spine, item.spine_ratio = "", 0


def state_of(item) -> dict | None:
    """What history.py keeps of it. None for a drawn one that nobody chose."""
    if not item.spine and not item.spine_own:
        return None
    return {"name": item.spine, "ratio": item.spine_ratio, "own": item.spine_own}


def as_it_was(item, was: dict | None) -> bool:
    """Undoes the other functions. False when its file is gone for good."""
    was = was or {"name": "", "ratio": 0, "own": False}
    if was["name"] and not old_pictures.take_back(was["name"], item=item):
        return False
    _put(item, was["name"], was["ratio"], was["own"])
    return True


def _replaced(item, old: dict | None, new: dict | None) -> None:
    """The file of the old one stays for a while when someone can undo this."""
    name = old and old["name"]
    if history.is_kept():
        if name:
            old_pictures.keep(name, item=item)
        history.note(item, "spine", old, new)
    elif name:
        transaction.on_commit(lambda: covers.remove(name))


def _put(item, name: str, ratio: float, own: bool) -> None:
    """Writes only these columns, so nothing that changed meanwhile is lost."""
    old = state_of(item)
    item.write(spine=name, spine_ratio=ratio, spine_own=own)
    item.__dict__.pop("look", None)
    _replaced(item, old, state_of(item))


# ---- from the source


def fetch(source: str, source_id: str) -> Image.Image | None:
    """The spine that a source has for one thing. Raises SourceError when it can't answer."""
    found = lookup.spine(source, source_id)
    fetched = covers.fetch([found.url]) if found else None
    if not fetched:
        return None
    picture = fetched[1]
    try:
        if not found.edge:
            spine = cut(picture)
            return spine if spine.width <= spine.height * found.widest else None
        if abs(picture.width / picture.height - found.whole) > 0.03:
            return None  # another kind of case, or a scan with something around it
        return cut(picture, left=100 - found.edge)
    except covers.BadPicture:
        return None


@jobs.every(minutes=5)
def fetch_spines() -> None:
    """Asks for a few things each time, the new ones first. Apart from their details, so adding stays quick."""
    asked = Q(spine_asked_at=None)
    if refresh.period():
        asked |= Q(spine_asked_at__lt=timezone.now() - AGAIN)
    due = Item.objects.filter(asked, source__in=lookup.with_spines(), spine="", spine_own=False)
    due = due.filter(collection__binned_at=None).order_by(F("spine_asked_at").asc(nulls_first=True), "pk")
    failed = set()
    for item in for_a_job(due[:AT_A_TIME]):
        if item.source in failed:
            continue
        spine = None
        if not item.look.digital:
            try:
                with connections.asking_as(item.collection.owner):
                    spine = fetch(item.source, item.source_id)
            except lookup.SourceError as exc:
                log.info("no spines for now: %s", exc)
                failed.add(item.source)
                continue
            except Exception:  # one picture that can't be used doesn't keep the rest waiting
                log.exception("no spine for %s", item.pk)
        _take(item, spine)


def _take(item, spine) -> None:
    """Keeps what came, unless someone was quicker or the thing is another edition by now."""
    with transaction.atomic():
        fresh = Item.objects.select_for_update().filter(pk=item.pk).first()
        if not fresh or (fresh.source, fresh.source_id) != (item.source, item.source_id):
            return
        Item.objects.filter(pk=item.pk).update(spine_asked_at=timezone.now())
        if spine and not fresh.spine and not fresh.spine_own:
            keep(fresh, spine, own=False)
