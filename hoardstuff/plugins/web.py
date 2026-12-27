"""Talking to a service with someone's account. Nothing here is cached or logged, since it is theirs."""

import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit

import requests
from django.utils.translation import gettext as _

from hoardstuff.lookup import limits
from hoardstuff.lookup.doubt import loads
from hoardstuff.lookup.http import SourceError, reaching, read, user_agent

log = logging.getLogger(__name__)
MAX_BYTES = 20 * 1024 * 1024
# How long all requests in a block may take together, and how much they may bring: [until, bytes left].
_allowed: ContextVar[list | None] = ContextVar("allowed", default=None)


class ServiceError(SourceError):
    """The service couldn't do it. The message is shown to the person."""


class SignInNeeded(ServiceError):
    """The key or token doesn't work any more, so trying again is no use until the person gives a new one."""


class Refused(SignInNeeded):
    """The service itself didn't accept what it was sent."""


class Busy(ServiceError):
    """Asked too often. *wait* is how many seconds the service wants to be left alone."""

    def __init__(self, message: str, wait: int):
        super().__init__(message)
        self.wait = wait


class Full(ServiceError):
    """The account has reached a limit of the service, so it takes nothing more until the person makes room."""


@contextmanager
def at_most(seconds: int, size: int):
    """Stops the requests in this block when they go on for too long. A list comes in pages, and a service that never
    says which is the last would otherwise be asked for ever, while everyone else's accounts wait."""
    before = _allowed.set([time.monotonic() + seconds, size])
    try:
        yield
    finally:
        _allowed.reset(before)


def _path(url: str, hide: str) -> str:
    path = urlsplit(url).path
    return path.replace(hide, "…") if hide else path


def send(
    name: str, url: str, *, json: dict | None = None, form: dict | None = None, headers: dict | None = None,
    params: dict | None = None, method: str = "", timeout: tuple[int, int] = (5, 35), verify: bool | str = True,
    text: bool = False, hide: str = "",
):  # fmt: skip
    """The status and the JSON of what a service answers. With *json* or *form* this is a POST, unless *method* says
    otherwise. Redirects aren't followed, so a key only ever goes to the address it is meant for. With *text* a 200
    comes back as it was sent, for a service that doesn't answer in JSON. *hide* is kept out of the log, for a service
    that wants someone's token in the address itself."""
    if not url.startswith("https://"):
        raise ValueError("only https addresses")
    limits.check(url)
    allowed = _allowed.get()
    if allowed and (time.monotonic() > allowed[0] or allowed[1] < 0):
        log.warning("%s goes on for too long", name)
        raise ServiceError(_("%(name)s sent more than expected.") % {"name": name})
    sent = {"User-Agent": user_agent(), "Accept": "application/json", **(headers or {})}
    method = method or ("GET" if json is None and form is None else "POST")
    with (
        reaching(name, ServiceError),
        requests.request(
            method, url, json=json, data=form, params=params, headers=sent, timeout=timeout, stream=True,
            allow_redirects=False, verify=verify,
        ) as answer,
    ):  # fmt: skip
        if answer.status_code == 429:
            log.warning("%s has had too many requests", name)
            wait = answer.headers.get("Retry-After", "")
            raise Busy(
                _("%(name)s has had too many requests for now.") % {"name": name},
                int(wait) if wait.isdecimal() and len(wait) < 9 else 60,
            )
        status, body = answer.status_code, read(name, answer, MAX_BYTES, ServiceError)
    if allowed:
        allowed[1] -= len(body)
    if text and status == 200:
        return status, body.decode(errors="replace")
    try:
        return status, loads(body)
    except ValueError as exc:
        if status == 200:
            log.warning("%s sent something that isn't JSON from %s", name, _path(url, hide))
            raise ServiceError(_("%(name)s sent something that can't be read.") % {"name": name}) from exc
        return status, None


def ask(
    name: str, url: str, *, json: dict | None = None, headers: dict | None = None, params: dict | None = None,
    statuses: tuple[int, ...] = (200,), method: str = "", form: dict | None = None, hide: str = "",
):  # fmt: skip
    """What a service answers when all is well, read as JSON. With *json* or *form* this is a POST, unless
    *method* says otherwise. *hide* is kept out of the log."""
    status, answer = send(name, url, json=json, form=form, headers=headers, params=params, method=method, hide=hide)
    if status not in statuses:
        # Without what was asked for or answered, which is someone's own.
        log.warning("%s answered %s to %s", name, status, _path(url, hide))
    if status in (401, 403):
        raise Refused(_("%(name)s no longer lets HoardStuff in. Link your account again.") % {"name": name})
    if status == 420:
        raise Full(_("%(name)s takes no more, because your account there is full.") % {"name": name})
    if status not in statuses:
        raise ServiceError(_("%(name)s answered with an error (%(status)s).") % {"name": name, "status": status})
    return answer
