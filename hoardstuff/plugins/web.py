"""Talking to a service with someone's account. Nothing here is cached or logged, since it is theirs."""

import json as jsonlib
import logging

import requests

from hoardstuff.lookup.http import user_agent

log = logging.getLogger(__name__)
MAX_BYTES = 20 * 1024 * 1024


class ServiceError(Exception):
    """The service couldn't do it. The message is shown to the person."""


class SignInNeeded(ServiceError):
    """The key or token doesn't work any more, so trying again is no use until the person gives a new one."""


class Busy(ServiceError):
    """Asked too often. *wait* is how many seconds the service wants to be left alone."""

    def __init__(self, message: str, wait: int):
        super().__init__(message)
        self.wait = wait


def ask(name: str, url: str, *, json: dict | None = None, headers: dict | None = None, params: dict | None = None):
    """What a service answers, read as JSON. With *json* this is a POST. Redirects aren't followed, so a key
    only ever goes to the address it is meant for."""
    if not url.startswith("https://"):
        raise ValueError("only https addresses")
    sent = {"User-Agent": user_agent(), "Accept": "application/json", **(headers or {})}
    try:
        with requests.request(
            "GET" if json is None else "POST", url, json=json, params=params, headers=sent,
            timeout=(5, 35), stream=True, allow_redirects=False,
        ) as answer:  # fmt: skip
            if answer.status_code in (401, 403):
                raise SignInNeeded(f"{name} no longer accepts this key. Make a new one there and enter it here.")
            if answer.status_code == 429:
                wait = answer.headers.get("Retry-After", "")
                raise Busy(f"{name} has had too many requests for now.", int(wait) if wait.isdecimal() else 60)
            if answer.status_code != 200:
                raise ServiceError(f"{name} answered with an error ({answer.status_code}).")
            body = answer.raw.read(MAX_BYTES + 1, decode_content=True)
    except requests.RequestException as exc:
        log.warning("%s could not be reached: %s", name, type(exc).__name__)
        raise ServiceError(f"{name} could not be reached.") from exc
    if len(body) > MAX_BYTES:
        raise ServiceError(f"{name} sent more than expected.")
    try:
        return jsonlib.loads(body)
    except ValueError as exc:
        raise ServiceError(f"{name} sent something that can't be read.") from exc
