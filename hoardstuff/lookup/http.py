"""Requests to outside sources: cached, paced to what each source allows, and size-limited."""

import hashlib
import logging
import time
import zlib

import requests
from django.core.cache import cache
from django.utils.translation import gettext as _

from hoardstuff import VERSION, siteconfig

log = logging.getLogger(__name__)
KEEP = 24 * 60 * 60
MAX_BYTES = 5 * 1024 * 1024
# MusicBrainz answers 503 when it is asked a moment too soon, and 502 or 504 when it is busy with others.
BUSY = (502, 503, 504)
BUSY_WAITS = (1.5, 3)


class SourceError(Exception):
    """A source couldn't answer. The text is shown to the person who searched."""

    def __init__(self, text: str, status: int = 0):
        super().__init__(text)
        self.status = status  # the HTTP status, when it did answer


def user_agent() -> str:
    contact = siteconfig.get("lookup_contact") or "+https://github.com/raetha/hoardstuff"
    return f"HoardStuff/{VERSION} ({contact})"


def _wait_turn(name: str, seconds: int) -> None:
    """Holds a request back until *seconds* have passed since the last one to this source."""
    deadline = time.monotonic() + 8
    while not cache.add("pace:" + name.replace(" ", ""), 1, seconds):
        if time.monotonic() > deadline:
            raise SourceError(_("%(name)s is busy with other searches. Try again in a moment.") % {"name": name})
        time.sleep(0.1)


def _ask(name: str, asked: str, headers: dict, last: bool, body: bytes | None = None) -> bytes | None:
    """One request. None when the source is only busy, unless this was the *last* try."""
    more = {} if body is None else {"data": body, "allow_redirects": False}
    send = requests.get if body is None else requests.post
    try:
        with send(
            asked, headers={"User-Agent": user_agent(), **headers}, timeout=(5, 12), stream=True, **more
        ) as answer:
            if answer.status_code == 404:
                return b""
            if answer.status_code in BUSY and not last:
                return None
            if answer.status_code != 200:
                log.warning("%s answered %s", name, answer.status_code)
            if answer.status_code in (401, 403):
                raise SourceError(
                    _("%(name)s refused the request. Check its key.") % {"name": name}, answer.status_code
                )
            if answer.status_code == 429:
                raise SourceError(
                    _("%(name)s has had too many requests for now. Try again later.") % {"name": name}, 429
                )
            if answer.status_code != 200:
                raise SourceError(
                    _("%(name)s answered with an error (%(status_code)s).")
                    % {"name": name, "status_code": answer.status_code},
                    answer.status_code,
                )
            # Wikidata says with a 200 that it couldn't search, which would otherwise look like finding nothing.
            if trouble := answer.headers.get("MediaWiki-API-Error"):
                log.warning("%s answered %s", name, trouble)
                if not last:
                    return None
                raise SourceError(
                    _("%(name)s answered with an error (%(status_code)s).") % {"name": name, "status_code": trouble}
                )
            found = answer.raw.read(MAX_BYTES + 1, decode_content=True)
    except requests.RequestException as exc:
        # Only the kind of failure: the address can hold a key.
        log.warning("%s could not be reached: %s", name, type(exc).__name__)
        raise SourceError(_("%(name)s could not be reached.") % {"name": name}) from exc
    if len(found) > MAX_BYTES:
        log.warning("%s sent more than expected", name)
        raise SourceError(_("%(name)s sent more than expected.") % {"name": name})
    return found


def ask_once(name: str, url: str, body: bytes, headers: dict | None = None) -> bytes:
    """Sends *body* and gives back the answer, which isn't kept. For what is secret or used up, such as a token."""
    return _ask(name, url, headers or {}, last=True, body=body)


def fetch(
    name: str, url: str, params: dict | None = None, headers: dict | None = None, pace: int = 0,
    body: bytes | None = None, keep: int = KEEP,
) -> bytes:  # fmt: skip
    """What *name* answers, or b"" when it has nothing at that address. A question in the *body* is a POST. The
    answer is kept for *keep* seconds."""
    asked = requests.Request("GET", url, params=params).prepare().url
    key = "answer:" + hashlib.sha256(f"{asked}|{sorted((headers or {}).items())}|{body}".encode()).hexdigest()
    if (kept := cache.get(key)) is not None:
        return zlib.decompress(kept)
    for wait in (*BUSY_WAITS, None):
        if pace:
            _wait_turn(name, pace)
        found = _ask(name, asked, headers or {}, last=wait is None, body=body)
        if found is not None:
            break
        time.sleep(wait)
    cache.set(key, zlib.compress(found, 1), keep)  # thousands of these can wait in memory
    return found
