"""Cover pictures: fetched or uploaded, always re-encoded here before anyone sees them."""

import io
import ipaddress
import logging
import socket
import uuid
from urllib.parse import urljoin, urlsplit

import requests
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from PIL import Image, ImageOps

log = logging.getLogger(__name__)

MAX_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 50_000_000
SIZES = {"": 900, "-s": 320}


class BadPicture(Exception):
    pass


def _public_address(url: str) -> bool:
    """False for anything that could lead to this server's own network."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        return False
    try:
        found = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return False
    return bool(found) and all(ipaddress.ip_address(entry[4][0]).is_global for entry in found)


def download(url: str) -> bytes:
    from hoardstuff.lookup.http import user_agent

    for _ in range(5):
        if not _public_address(url):
            raise BadPicture(f"not a public https address: {urlsplit(url).hostname}")
        with requests.get(
            url, headers={"User-Agent": user_agent()}, timeout=(5, 15), stream=True, allow_redirects=False
        ) as answer:
            if answer.is_redirect:
                url = urljoin(url, answer.headers["Location"])
                # The Cover Art Archive redirects to plain http.
                url = url.replace("http://", "https://", 1)
                continue
            if answer.status_code != 200:
                raise BadPicture(f"{urlsplit(url).hostname} answered {answer.status_code}")
            body = bytearray()
            for chunk in answer.iter_content(65536):
                body += chunk
                if len(body) > MAX_BYTES:
                    raise BadPicture("larger than 12 MB")
            return bytes(body)
    raise BadPicture("too many redirects")


def _spine_color(picture: Image.Image) -> str:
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


def read(raw: bytes) -> Image.Image:
    """The picture in *raw*, or BadPicture."""
    try:
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP", "GIF"]) as opened:
            if opened.width * opened.height > MAX_PIXELS:
                raise BadPicture("too many pixels")
            # Some sources answer with a 1x1 dot when they have no cover.
            if min(opened.size) < 20:
                raise BadPicture("too small to be a cover")
            return ImageOps.exif_transpose(opened).convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise BadPicture("not a picture") from exc


def _store(picture: Image.Image) -> tuple[str, str]:
    """Saves a picture in both sizes. Returns its name and spine colour."""
    name = f"{uuid.uuid4().hex}.jpg"
    for suffix, size in SIZES.items():
        copy = picture.copy()
        copy.thumbnail((size, size))
        out = io.BytesIO()
        copy.save(out, "JPEG", quality=84, progressive=True)
        default_storage.save(path(name, suffix), ContentFile(out.getvalue()))
    return name, _spine_color(picture)


def path(name: str, suffix: str = "") -> str:
    stem = name.removesuffix(".jpg")
    return f"covers/{stem[:2]}/{stem}{suffix}.jpg"


def remove(name: str) -> None:
    for suffix in SIZES if name else ():
        default_storage.delete(path(name, suffix))


def attach(item, picture: Image.Image) -> None:
    """Gives an item a new cover in place of its old one. The caller saves the item."""
    old = item.cover
    item.cover, item.cover_color = _store(picture)
    remove(old)


def attach_from(item, url: str) -> bool:
    """The same from an address a lookup gave. An item without its cover is still worth saving."""
    try:
        attach(item, read(download(url)))
        return True
    except (BadPicture, requests.RequestException) as exc:
        log.info("no cover from %s: %s", urlsplit(url).hostname, exc)
        return False
