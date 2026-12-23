"""Talking to a service with someone's account. Nothing here is cached or logged, since it is theirs."""

import json as jsonlib
import logging

import requests

from hoardstuff.lookup.http import SourceError, user_agent

log = logging.getLogger(__name__)
MAX_BYTES = 20 * 1024 * 1024


class ServiceError(SourceError):
    """The service couldn't do it. The message is shown to the person."""


class SignInNeeded(ServiceError):
    """The key or token doesn't work any more, so trying again is no use until the person gives a new one."""


class Busy(ServiceError):
    """Asked too often. *wait* is how many seconds the service wants to be left alone."""

    def __init__(self, message: str, wait: int):
        super().__init__(message)
        self.wait = wait


def send(
    name: str, url: str, *, json: dict | None = None, form: dict | None = None, headers: dict | None = None,
    params: dict | None = None, method: str = "", timeout: tuple[int, int] = (5, 35), verify: bool | str = True,
):  # fmt: skip
    """The status and the JSON of what a service answers. With *json* or *form* this is a POST, unless *method* says
    otherwise. Redirects aren't followed, so a key only ever goes to the address it is meant for."""
    if not url.startswith("https://"):
        raise ValueError("only https addresses")
    sent = {"User-Agent": user_agent(), "Accept": "application/json", **(headers or {})}
    method = method or ("GET" if json is None and form is None else "POST")
    try:
        with requests.request(
            method, url, json=json, data=form, params=params, headers=sent, timeout=timeout, stream=True,
            allow_redirects=False, verify=verify,
        ) as answer:  # fmt: skip
            if answer.status_code == 429:
                wait = answer.headers.get("Retry-After", "")
                raise Busy(f"{name} has had too many requests for now.", int(wait) if wait.isdecimal() else 60)
            status, body = answer.status_code, answer.raw.read(MAX_BYTES + 1, decode_content=True)
    except requests.RequestException as exc:
        log.warning("%s could not be reached: %s", name, type(exc).__name__)
        raise ServiceError(f"{name} could not be reached.") from exc
    if len(body) > MAX_BYTES:
        raise ServiceError(f"{name} sent more than expected.")
    try:
        return status, jsonlib.loads(body)
    except ValueError as exc:
        if status == 200:
            raise ServiceError(f"{name} sent something that can't be read.") from exc
        return status, None


def ask(
    name: str, url: str, *, json: dict | None = None, headers: dict | None = None, params: dict | None = None,
    statuses: tuple[int, ...] = (200,), method: str = "",
):  # fmt: skip
    """What a service answers when all is well, read as JSON. With *json* this is a POST, unless *method* says
    otherwise."""
    status, answer = send(name, url, json=json, headers=headers, params=params, method=method)
    if status in (401, 403):
        raise SignInNeeded(f"{name} no longer lets HoardStuff in. Link your account again.")
    if status not in statuses:
        raise ServiceError(f"{name} answered with an error ({status}).")
    return answer
