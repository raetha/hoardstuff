"""What every address of the API has in common. One is a function with @door above it, which gets the request and gives
what to answer, as plain data. The rest happens here: letting the program in, reading what it sent, and telling what is
wrong in the same way everywhere.

    @door("GET", "items/<int:pk>", gives=shapes.ITEM, about="One thing.")
    def item(request, pk): ...

What is said above a function is also the description of the API (describing.py), so neither can go without the other.
Descriptions are in English only, for whoever writes a program. What a person may read, the `detail` of an error, is in
the language of whoever the program is there for."""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.http import Http404, HttpResponse, HttpResponseBase, JsonResponse
from django.urls import path
from django.utils import translation
from django.utils.cache import get_conditional_response, patch_vary_headers, set_response_etag
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt

from hoardstuff import extras
from hoardstuff.accounts import two_step
from hoardstuff.together import is_clash

from . import ROOT

log = logging.getLogger(__name__)


class Wrong(Exception):  # noqa: N818 - it says what a program got wrong
    """Ends a request with an error. *code* is for programs and never changes, *says* is for people, and *fields* has
    what is wrong with each part of what was sent."""

    def __init__(self, status: int, code: str, says: str, *, fields: dict | None = None, **more):
        super().__init__(code)
        self.status, self.code, self.says, self.fields, self.more = status, code, says, fields, more


@dataclass(frozen=True)
class Asked:
    """Something that the address can have behind its question mark."""

    name: str
    about: str
    shape: dict = field(default_factory=lambda: {"type": "string"}, hash=False)


@dataclass(frozen=True)
class Door:
    method: str
    address: str
    work: Callable
    gives: dict | None  # what it answers with, or None for a file
    about: str
    more: str
    group: str
    asks: tuple[Asked, ...]
    of: str  # the feature that it is part of (extras/)

    @property
    def changes(self) -> bool:
        return self.method not in ("GET", "HEAD")


DOORS: dict[str, dict[str, Door]] = {}  # by address, and then by method


def door(method: str, address: str, *, gives, about: str, group: str, more: str = "", asks=(), of: str = ""):
    def register(work):
        DOORS.setdefault(address, {})[method] = Door(
            method, address, work, gives, about, more, group, tuple(asks), of
        )  # fmt: skip
        return work

    return register


# ---- answering


def problem(status: int, code: str, says: str, *, fields: dict | None = None, **more) -> JsonResponse:
    """An error as RFC 9457 has it."""
    told = {"type": "about:blank", "status": status, "code": code, "detail": str(says)}
    if fields:
        told["fields"] = fields
    return JsonResponse(told | more, status=status, content_type="application/problem+json")


def _refused(request, error: Exception) -> JsonResponse | None:
    """What to say about an error, or None for one that nobody expected."""
    match error:
        case Wrong():
            return problem(error.status, error.code, error.says, fields=error.fields, **error.more)
        case Http404():
            return problem(404, "not_found", _("There is nothing here, or it isn't shared with you."))
        case PermissionDenied():
            return problem(403, "not_allowed", _("You can't do that here."))
        case SuspiciousOperation():
            return problem(400, "unreadable", _("That can't be read."))
    if is_clash(request, error):
        log.info("a program was too late: %r", error)
        return problem(409, "clash", _("Someone else changed this at the same moment. Nothing is saved. Try again."))
    return None


def _may_enter(request, door: Door) -> None:
    if request.token is None:
        raise Wrong(401, "no_token", _("This needs a token that works. Make one under Your account."))
    if two_step.must_add(request):
        raise Wrong(403, "two_step_needed", _("This server asks for two-step sign-in. Turn it on under Your account."))
    if door.changes and not request.token.changes:
        raise Wrong(403, "only_looks", _("This token is only for looking."))
    if door.of and not extras.is_on(door.of):
        raise Wrong(404, "turned_off", str(extras.every()[door.of].is_off))


def _language(request) -> str:
    """The one that the program asks for, if this server has it. Otherwise it stays that of the person."""
    if not request.headers.get("Accept-Language"):
        return translation.get_language()
    from django.utils.translation.trans_real import parse_accept_lang_header

    for code, _how_much in parse_accept_lang_header(request.headers["Accept-Language"]):
        try:
            return translation.get_supported_language_variant(code)
        except LookupError:
            continue
    return translation.get_language()


def _answer(request, doors: dict[str, Door], given: dict):
    door = doors.get("GET" if request.method == "HEAD" else request.method)
    if door is None:
        answer = problem(405, "wrong_method", _("That can't be done here."))
        answer["Allow"] = ", ".join(sorted(doors))
        return answer
    try:
        _may_enter(request, door)
        found = door.work(request, **given)
    except Exception as error:
        answer = _refused(request, error)
        if answer is None:
            log.exception("the API failed at %s", door.address)
            answer = problem(500, "failed", _("Something went wrong here. The server's log says what."))
        if answer.status_code == 401:
            answer["WWW-Authenticate"] = "Bearer"
        return answer
    if isinstance(found, HttpResponseBase):  # a file, or an answer with more to say than its content
        return found
    return HttpResponse(status=204) if found is None else JsonResponse(found, json_dumps_params={"ensure_ascii": False})


def _view(doors: dict[str, Door]):
    @csrf_exempt  # a browser never sends a token by itself, and being signed in in one counts for nothing
    @login_not_required  # _may_enter asks
    def view(request, **given):
        with translation.override(_language(request)):
            answer = _answer(request, doors, given)
            answer["Content-Language"] = translation.get_language()
        patch_vary_headers(answer, ["Authorization", "Accept-Language"])
        answer.headers.setdefault("Cache-Control", "private, no-cache")
        if request.method not in ("GET", "HEAD") or answer.status_code != 200 or answer.streaming:
            return answer
        # A program that asks often only gets what changed since.
        set_response_etag(answer)
        return get_conditional_response(request, etag=answer["ETag"], response=answer)

    return view


@csrf_exempt
@login_not_required
def nothing(request, rest: str = ""):
    return problem(404, "no_such_address", _("There is no such address."))


def sent(request) -> dict:
    """What a program sent as JSON."""
    if request.content_type != "application/json":
        raise Wrong(415, "not_json", _("Send JSON, and say so in Content-Type."))
    try:
        found = json.loads(request.body)
    except ValueError, RecursionError:
        raise Wrong(400, "unreadable", _("That isn't JSON.")) from None
    if not isinstance(found, dict):
        raise Wrong(400, "unreadable", _("Send an object."))
    if "\\u0000" in json.dumps(found):  # PostgreSQL can't keep one
        raise Wrong(400, "unreadable", _("That can't be read."))
    return found


def addresses() -> list:
    """For urls.py."""
    from . import describing, reading  # noqa: F401, they have the doors

    return [
        *(path(f"{ROOT}{address}", _view(doors)) for address, doors in DOORS.items()),
        path(f"{ROOT}openapi.json", describing.openapi, name="api_description"),
        path("api/<path:rest>", nothing),
        path("api/", nothing),
    ]
