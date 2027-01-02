"""Pictures of things: fetched or uploaded, always re-encoded here before anyone sees them."""

import io
import logging
import uuid
from contextlib import contextmanager
from typing import NamedTuple
from urllib.parse import urljoin, urlsplit

import requests
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.utils import timezone
from django.utils.translation import gettext as _
from PIL import Image, ImageOps

from hoardstuff import VERSION
from hoardstuff.lookup.http import body_of, is_public

from . import history
from .models import Picture

log = logging.getLogger(__name__)

MAX_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 50_000_000
SIZES = {"": 2000, "-m": 900, "-s": 320}
MOST = 12  # pictures of one thing


class BadPicture(Exception):
    pass


class NotNow(BadPicture):
    """There may be a picture, but it can't be had at the moment."""


class Stored(NamedTuple):
    """A picture whose files are written, for take()."""

    url: str
    name: str
    color: str
    width: int
    height: int


def _public_address(url: str) -> bool:
    """False for anything that could lead to this server's own network."""
    try:
        return is_public(url)
    except OSError as exc:
        raise NotNow(_("%(host)s could not be reached.") % {"host": urlsplit(url).hostname}) from exc


def download(url: str) -> bytes:
    # Without the contact address in Settings: that is for the sources, and a picture can be anywhere.
    agent = f"HoardStuff/{VERSION} (+https://github.com/raetha/hoardstuff)"
    for _hop in range(5):
        if not _public_address(url):
            raise BadPicture(_("not a public https address: %(host)s") % {"host": urlsplit(url).hostname})
        with requests.get(
            url, headers={"User-Agent": agent}, timeout=(5, 15), stream=True, allow_redirects=False
        ) as answer:
            if answer.is_redirect:
                url = urljoin(url, answer.headers["Location"])
                # The Cover Art Archive redirects to plain http.
                url = url.replace("http://", "https://", 1)
                continue
            if answer.status_code != 200:
                kind = NotNow if answer.status_code == 429 or answer.status_code >= 500 else BadPicture
                raise kind(
                    _("%(host)s answered %(code)s") % {"host": urlsplit(url).hostname, "code": answer.status_code}
                )
            body = body_of(answer, MAX_BYTES, within=30)
            if len(body) > MAX_BYTES:
                raise BadPicture(_("larger than 12 MB"))
            return body
    raise BadPicture(_("too many redirects"))


def spine_color(picture: Image.Image) -> str:
    """The most telling colour: common, but favouring a strong one over grey."""
    small = picture.resize((48, 48)).quantize(8)
    palette = small.getpalette()
    best, best_score = (60, 60, 60), -1.0
    for count, index in small.getcolors():
        r, g, b = palette[index * 3 : index * 3 + 3]
        score = count * (0.25 + (max(r, g, b) - min(r, g, b)) / 255)
        if score > best_score:
            best, best_score = (r, g, b), score
    return "#{:02x}{:02x}{:02x}".format(*best)


def read(raw: bytes, least: int = 20) -> Image.Image:
    """The picture in *raw*, or BadPicture."""
    try:
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP", "GIF"]) as opened:
            if opened.width * opened.height > MAX_PIXELS:
                raise BadPicture(_("too many pixels"))
            # Some sources answer with a 1x1 dot when they have no cover.
            if min(opened.size) < least:
                raise BadPicture(_("too small to be a cover"))
            return ImageOps.exif_transpose(opened).convert("RGB")
    except BadPicture:
        raise
    except Exception as exc:  # each format's reader has errors of its own for a file that is damaged
        raise BadPicture(_("not a picture")) from exc


def path(name: str, suffix: str = "") -> str:
    stem = name.removesuffix(".jpg")
    return f"covers/{stem[:2]}/{stem}{suffix}.jpg"


def remove(name: str) -> None:
    """Deletes a picture's files. Runs by itself when its Picture is deleted: see apps.py."""
    for suffix in SIZES:
        default_storage.delete(path(name, suffix))


def keep(picture: Image.Image) -> tuple[str, Image.Image]:
    """Stores a picture in every size, and gives its name and the largest one. Only pixels are kept, so not where
    a photo was taken."""
    name = f"{uuid.uuid4().hex}.jpg"
    largest = picture
    for suffix, size in SIZES.items():
        copy = picture.copy()
        copy.thumbnail((size, size))
        largest = largest if suffix else copy
        out = io.BytesIO()
        copy.save(out, "JPEG", quality=86, progressive=True)
        default_storage.save(path(name, suffix), ContentFile(out.getvalue()))
    return name, largest


def add(item, picture: Image.Image, *, by=None, source_url: str = "", caption: str = "", cut: str = ""):
    """Keeps a picture with a saved item."""
    name, largest = keep(picture)
    return item.pictures.create(
        name=name, color=spine_color(picture), width=largest.width, height=largest.height,
        added_by=by, source_url=source_url[:500], caption=caption, cut=cut,
    )  # fmt: skip


def opened(picture) -> Image.Image | None:
    """A picture that is here already, in its largest size. None when its file is gone or damaged."""
    return opened_as(picture.name)


def opened_as(name: str) -> Image.Image | None:
    """The same, by the name of its file."""
    try:
        with default_storage.open(path(name)) as stored:
            return read(stored.read())
    except (FileNotFoundError, BadPicture) as exc:  # fmt: skip
        log.info("could not open %s: %s", name, exc)
        return None


def copy(picture, item):
    """The same picture for another saved item, with files of its own. None when they are gone."""
    name = f"{uuid.uuid4().hex}.jpg"
    try:
        for suffix in SIZES:
            with default_storage.open(path(picture.name, suffix)) as stored:
                default_storage.save(path(name, suffix), ContentFile(stored.read()))
    except FileNotFoundError:
        remove(name)
        return None
    return item.pictures.create(
        name=name, color=picture.color, width=picture.width, height=picture.height, added_by=picture.added_by,
        source_url=picture.source_url, caption=picture.caption, cut=picture.cut,
    )  # fmt: skip


def show(item, picture) -> None:
    """Makes one of its pictures the cover, or none. The caller saves the item."""
    item.cover, item.cover_color = (picture.name, picture.color) if picture else ("", "")


def choose(item, picture) -> None:
    """The same, as someone's own choice, which a refresh then leaves alone."""
    show(item, picture)
    if picture is not None and picture.source_url:
        item.edited = [path for path in item.edited if path != "cover"]
    else:
        item.edited = sorted({*item.edited, "cover"})


def the_sources(item):
    return item.pictures.exclude(source_url="").last()


def show_the_sources(item) -> None:
    show(item, the_sources(item))


def drop(item, picture) -> None:
    """Takes a picture away, for good after a while. The source's is only put out of sight, since a refresh would
    fetch it again."""
    if picture.source_url:
        if item.cover == picture.name:
            choose(item, None)
        return
    from hoardstuff.seeing import keeping

    Picture.objects.filter(pk=picture.pk).update(dropped_at=timezone.now())
    keeping.settle([item.pk])  # its keywords go along
    history.note(item, "picture", picture.name, None)
    if item.cover == picture.name:
        show_the_sources(item)
        item.edited = [path for path in item.edited if path != "cover"]


def fetch(urls, *, sure: bool = False) -> tuple[str, Image.Image] | None:
    """The first of these addresses that has a picture. A thing without its cover is still worth saving.

    With *sure*, NotNow is raised when there is none, but one of them couldn't say so."""
    later = ""
    for url in urls:
        try:
            return url, read(download(url))
        except (BadPicture, requests.RequestException) as exc:
            log.info("no cover from %s: %s", urlsplit(url).hostname, exc)
            if not isinstance(exc, BadPicture) or isinstance(exc, NotNow):
                later = later or urlsplit(url).hostname
    if sure and later:
        raise NotNow(_("%(host)s could not be reached.") % {"host": later})
    return None


def lacks(item, urls) -> bool:
    """Whether the source has a picture for it that isn't here."""
    return bool(urls) and (item.synced.get("cover") != urls[0] or not the_sources(item))


@contextmanager
def stored(fetched):
    """Writes the files of what fetch() got, for take(). That takes a small machine a second, so it is done before
    the database is changed, and not while everyone else waits to change something too. They go if nothing took them."""
    if not fetched:
        yield None
        return
    url, picture = fetched
    name, largest = keep(picture)
    try:
        yield Stored(url, name, spine_color(picture), largest.width, largest.height)
    finally:
        if not Picture.objects.filter(name=name).exists():
            remove(name)


def take(item, urls, new: Stored | None) -> None:
    """Keeps this as the source's picture, in place of its last one. The caller saves the item."""
    if not new:
        return
    old = list(item.pictures.exclude(source_url=""))
    picture = item.pictures.create(
        name=new.name, color=new.color, width=new.width, height=new.height, source_url=new.url[:500]
    )
    if "cover" not in item.edited:
        show(item, picture)
    for replaced in old:
        replaced.delete()
    # The address asked for first, so a refresh can tell when the source has another picture.
    item.synced = {**item.synced, "cover": urls[0]}
