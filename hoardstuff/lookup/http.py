"""Requests to outside sources: cached, paced to what each source allows, and size-limited."""

import hashlib
import ipaddress
import logging
import socket
import time
import zlib
from contextlib import contextmanager
from urllib.parse import urljoin, urlsplit

import requests
import urllib3
from django.core.cache import cache
from django.utils.translation import gettext as _

from hoardstuff import VERSION, siteconfig

from . import limits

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


@contextmanager
def reaching(name: str, kind: type[SourceError] = SourceError):
    """Turns a connection that fails, also halfway through an answer, into something to show the person who waits."""
    try:
        yield
    except requests.RequestException as exc:
        # Only the kind of failure: the address can hold a key.
        log.warning("%s could not be reached: %s", name, type(exc).__name__)
        raise kind(_("%(name)s could not be reached.") % {"name": name}) from exc


def is_public(url: str) -> bool:
    """False for anything that could lead to this server's own network, and for what isn't https. Raises OSError when
    that can't be told at the moment."""
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.port not in (None, 443):
            return False
        found = socket.getaddrinfo(parts.hostname, 443, proto=socket.IPPROTO_TCP)
    except (OSError, ValueError) as exc:
        if getattr(exc, "errno", None) == socket.EAI_AGAIN:
            raise
        return False
    return bool(found) and all(ipaddress.ip_address(entry[4][0]).is_global for entry in found)


def _onward(url: str, to: str) -> str:
    """Where an answer sends us. Another server than the one that was asked has to be a public one with https, so that
    a service can't have us ask something of a machine in this server's own network."""
    # The Cover Art Archive and archive.org redirect to plain http.
    onward = urljoin(url, to).replace("http://", "https://", 1)
    if urlsplit(onward).netloc != urlsplit(url).netloc and not is_public(onward):
        raise requests.exceptions.InvalidURL("sent to an address that isn't public")
    return onward


@contextmanager
def getting(url: str, headers: dict, timeout: tuple[int, int]):
    """The answer to a GET, wherever it is. Another server than the one that was asked never gets a key."""
    for _hop in range(5):
        with requests.get(url, headers=headers, timeout=timeout, stream=True, allow_redirects=False) as answer:
            if not answer.is_redirect:
                yield answer
                return
            try:
                onward = _onward(url, answer.headers["Location"])
            except (OSError, ValueError) as exc:
                raise requests.ConnectionError("sent to an address that can't be used") from exc
        if urlsplit(onward).netloc != urlsplit(url).netloc:
            headers = {name: value for name, value in headers.items() if name in ("User-Agent", "Accept", "Range")}
        url = onward
    raise requests.TooManyRedirects("too many redirects")


def body_of(answer, most: int, within: int = 60) -> bytes:
    """What an answer holds, or a little more than *most* bytes of it. The timeouts of a request only count silence,
    so a server that sends a few bytes at a time could otherwise keep someone waiting for hours."""
    found, until = bytearray(), time.monotonic() + within
    try:
        while len(found) <= most and (part := answer.raw.read1(65536, decode_content=True)):
            found += part
            if time.monotonic() > until:
                raise requests.ReadTimeout("too slow")
    except urllib3.exceptions.HTTPError as exc:  # which requests only turns into its own when it reads by itself
        raise requests.ConnectionError(str(exc)) from exc
    return bytes(found)


def read(name: str, answer, most: int, kind: type[SourceError] = SourceError) -> bytes:
    found = body_of(answer, most)
    if len(found) > most:
        log.warning("%s sent more than expected", name)
        raise kind(_("%(name)s sent more than expected.") % {"name": name})
    return found


def _wait_turn(name: str, seconds: int) -> None:
    """Holds a request back until *seconds* have passed since the last one to this source."""
    deadline = time.monotonic() + 8
    while not cache.add("pace:" + name.replace(" ", ""), 1, seconds):
        if time.monotonic() > deadline:
            raise SourceError(_("%(name)s is busy with other searches. Try again in a moment.") % {"name": name})
        time.sleep(0.1)


@contextmanager
def _posting(url: str, headers: dict, timeout: tuple[int, int], body: bytes):
    with requests.post(url, headers=headers, timeout=timeout, stream=True, data=body, allow_redirects=False) as answer:
        yield answer


def _ask(name: str, asked: str, headers: dict, last: bool, body: bytes | None = None) -> bytes | None:
    """One request. None when the source is only busy, unless this was the *last* try."""
    sent, timeout = {"User-Agent": user_agent(), **headers}, (5, 12)
    if body is None:
        asking = getting(asked, sent, timeout)
    else:
        asking = _posting(asked, sent, timeout, body)
    with reaching(name), asking as answer:
        if answer.status_code == 404:
            return b""
        if answer.status_code in BUSY and not last:
            return None
        if answer.status_code != 200:
            log.warning("%s answered %s", name, answer.status_code)
        if answer.status_code in (401, 403):
            raise SourceError(_("%(name)s refused the request. Check its key.") % {"name": name}, answer.status_code)
        if answer.status_code == 429:
            raise SourceError(_("%(name)s has had too many requests for now. Try again later.") % {"name": name}, 429)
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
        return read(name, answer, MAX_BYTES)


def ask_once(name: str, url: str, body: bytes, headers: dict | None = None) -> bytes:
    """Sends *body* and gives back the answer, which isn't kept. For what is secret or used up, such as a token."""
    limits.check(url)
    return _ask(name, url, headers or {}, last=True, body=body)


def fetch(
    name: str, url: str, params: dict | None = None, headers: dict | None = None, pace: int = 0,
    body: bytes | None = None, keep: int = KEEP,
) -> bytes:  # fmt: skip
    """What *name* answers, or b"" when it has nothing at that address. A question in the *body* is a POST. The
    answer is kept for *keep* seconds."""
    limits.check(url)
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
