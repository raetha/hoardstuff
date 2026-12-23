"""Requests to outside sources: cached, paced to what each source allows, and size-limited."""

import hashlib
import logging
import time

import requests
from django.core.cache import cache

from hoardstuff import VERSION, siteconfig

log = logging.getLogger(__name__)
KEEP = 24 * 60 * 60
MAX_BYTES = 5 * 1024 * 1024
# MusicBrainz answers 503 when it is asked a moment too soon, or is busy with others. The others mean much the same.
BUSY = (502, 503, 504)
BUSY_WAITS = (1.5, 3)


class SourceError(Exception):
    """A source couldn't answer. The text is shown to the person who searched."""


def user_agent() -> str:
    contact = siteconfig.get("lookup_contact") or "+https://github.com/raetha/hoardstuff"
    return f"HoardStuff/{VERSION} ({contact})"


def _wait_turn(name: str, seconds: int) -> None:
    """Holds a request back until *seconds* have passed since the last one to this source."""
    deadline = time.monotonic() + 8
    while not cache.add("pace:" + name.replace(" ", ""), 1, seconds):
        if time.monotonic() > deadline:
            raise SourceError(f"{name} is busy with other searches. Try again in a moment.")
        time.sleep(0.1)


def _ask(name: str, asked: str, headers: dict, last: bool) -> bytes | None:
    """One request. None when the source is only busy, unless this was the *last* try."""
    try:
        with requests.get(
            asked, headers={"User-Agent": user_agent(), **headers}, timeout=(5, 12), stream=True
        ) as answer:
            if answer.status_code == 404:
                return b""
            if answer.status_code in BUSY and not last:
                return None
            if answer.status_code in (401, 403):
                raise SourceError(f"{name} refused the request. Check its key in Settings.")
            if answer.status_code == 429:
                raise SourceError(f"{name} has had too many requests for now. Try again later.")
            if answer.status_code != 200:
                raise SourceError(f"{name} answered with an error ({answer.status_code}).")
            body = answer.raw.read(MAX_BYTES + 1, decode_content=True)
    except requests.RequestException as exc:
        # Only the kind of failure: the address can hold a key.
        log.warning("%s could not be reached: %s", name, type(exc).__name__)
        raise SourceError(f"{name} could not be reached.") from exc
    if len(body) > MAX_BYTES:
        raise SourceError(f"{name} sent more than expected.")
    return body


def fetch(name: str, url: str, params: dict | None = None, headers: dict | None = None, pace: int = 0) -> bytes:
    """The body of an answer from *name*, or b"" when it has nothing at that address."""
    asked = requests.Request("GET", url, params=params).prepare().url
    key = "lookup:" + hashlib.sha256(f"{asked}|{sorted((headers or {}).items())}".encode()).hexdigest()
    if (kept := cache.get(key)) is not None:
        return kept
    for wait in (*BUSY_WAITS, None):
        if pace:
            _wait_turn(name, pace)
        body = _ask(name, asked, headers or {}, last=wait is None)
        if body is not None:
            break
        time.sleep(wait)
    cache.set(key, body, KEEP)
    return body
