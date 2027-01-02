"""The description of the API in OpenAPI 3.1, made from what stands above each function. Anyone can read it without a
token: it is the same on every server of this version, and says nothing about what is on one."""

import re
from functools import cache

from django.contrib.auth.decorators import login_not_required
from django.http import JsonResponse

from hoardstuff import VERSION

from . import ROOT, shapes
from .doors import DOORS, Door

ABOUT = """HoardStuff for other programs. The guide is at https://raetha.github.io/hoardstuff/guide/api.html.

Send a token in the header of every request: `Authorization: Bearer hoard_…`. People make one under **Your account**. A
program sees what the person who made it sees, and nothing else.

Every error has a `code` that stays the same, and a `detail` for people.

Names can be added to answers, and values to lists of choices, without a new version of the API. Ignore what you don't
know. What is there stays as it is for as long as the address says v1."""
GROUPS = {
    "Server": "Which server this is, and what is on it in numbers.",
    "Types": "What a collection can be of. A server can have types that nobody has heard of yet.",
    "Collections": "What people collect, and who shares it.",
    "Things": "What is in the collections.",
    "Places": "Where things are kept.",
}
ERRORS = {
    "400": "Something in the request can't be used.", "401": "The token isn't there, or doesn't work.",
    "403": "The token or its person may not do that.", "404": "There is nothing here that you can see.",
}  # fmt: skip
KINDS = {"int": shapes.NUMBER, "slug": shapes.TEXT, "str": shapes.TEXT}


def _path(address: str) -> tuple[str, list[dict]]:
    """A Django address as OpenAPI writes it, and what has to be filled in."""
    parts = re.findall(r"<(\w+):(\w+)>", address)
    told = [{"name": name, "in": "path", "required": True, "schema": KINDS[kind]} for kind, name in parts]
    return f"/{re.sub(r'<\w+:(\w+)>', r'{\1}', address)}", told


def _asks(door: Door) -> list[dict]:
    found = []
    for one in door.asks:
        told = {"name": one.name, "in": "query", "description": one.about, "schema": one.shape}
        found.append(told | ({"style": "form", "explode": True} if one.shape.get("type") == "object" else {}))
    return found


def _work(door: Door, parts: list[dict]) -> dict:
    gives = {"image/jpeg": {"schema": {"type": "string", "format": "binary"}}}
    if door.gives is not None:
        gives = {"application/json": {"schema": door.gives}}
    wrong = {"application/problem+json": {"schema": shapes.PROBLEM}}
    return {
        "operationId": door.work.__name__,
        "tags": [door.group],
        "summary": door.about,
        **({"description": door.more} if door.more else {}),
        "parameters": [*parts, *_asks(door)],
        "responses": {
            "200": {"description": "This is it.", "content": gives},
            **{status: {"description": says, "content": wrong} for status, says in ERRORS.items()},
        },
    }


@cache
def description() -> dict:
    paths = {}
    for address, doors in DOORS.items():
        name, parts = _path(address)
        paths[name] = {method.lower(): _work(door, parts) for method, door in doors.items()}
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "HoardStuff", "version": VERSION, "description": ABOUT,
            "license": {"name": "FSL-1.1-ALv2", "url": "https://github.com/raetha/hoardstuff/blob/main/LICENSE.md"},
        },
        "servers": [{"url": f"/{ROOT.rstrip('/')}"}],
        "security": [{"token": []}],
        "tags": [{"name": name, "description": about} for name, about in GROUPS.items()],
        "paths": paths,
        "components": {
            "schemas": shapes.NAMED,
            "securitySchemes": {
                "token": {"type": "http", "scheme": "bearer", "description": "Made under Your account."}
            },
        },
    }  # fmt: skip


@login_not_required
def openapi(request):
    answer = JsonResponse(description(), json_dumps_params={"ensure_ascii": False})
    answer["Cache-Control"] = "public, max-age=3600"
    return answer
