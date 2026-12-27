"""The pages that plugins have for themselves, all below that of a collection."""

import gzip
import logging
from contextlib import nullcontext
from functools import cache
from pathlib import Path

from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseNotAllowed
from django.shortcuts import redirect, render

from hoardstuff import popups
from hoardstuff.inventory.access import open_collection
from hoardstuff.packages import plugin_checking
from hoardstuff.together import is_clash

from . import running
from .here import Here
from .shown import Away

log = logging.getLogger(__name__)


@cache  # there are only a few, and they never change while HoardStuff runs
def _content(path: Path) -> bytes:
    return gzip.compress(path.read_bytes(), mtime=0)


def file(request, plugin: str, mark: str, name: str):
    """A file of a plugin, for the browser: a script, or something that one reads."""
    installed = running.loaded().get(plugin)
    path = installed and plugin_checking.FILE.fullmatch(name) and installed.folder / "files" / name
    if not path or not path.is_file() or installed.file(name) != request.path:
        raise Http404
    kind = "text/javascript; charset=utf-8" if path.suffix == ".js" else "application/octet-stream"
    if "gzip" in request.headers.get("Accept-Encoding", ""):
        answer = HttpResponse(_content(path), content_type=kind, headers={"Content-Encoding": "gzip"})
    else:
        answer = HttpResponse(path.read_bytes(), content_type=kind)
    answer["Cache-Control"] = "private, max-age=31536000, immutable"
    answer["Vary"] = "Accept-Encoding"
    return answer


def page(request, pk: int, plugin: str, rest: str):
    installed = running.loaded().get(plugin)
    found = installed and installed.page(rest)
    if not found:
        raise Http404
    shelf = open_collection(request.user, pk)
    if plugin not in shelf.type.plugins:
        raise Http404
    where, numbers = found
    if where.post and request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    here = Here(request, shelf, installed)
    try:
        # All that a form changes, or none of it. A page that is just opened changes nothing, and nothing is kept in
        # memory from the middle of a change: see kept.py.
        with transaction.atomic() if here.is_form else nullcontext():
            answer = where.method(here, *numbers)
            if not isinstance(answer, Away):
                context = {"title": answer.title, "shown": installed.render(here, answer), "wide": answer.wide}
                return render(request, "plugin_page.html", context)
    except Http404, PermissionDenied, SuspiciousOperation:
        raise
    except Exception as error:
        if is_clash(request, error):
            raise
        log.exception("the plugin %s failed at %s", plugin, rest)
        return render(request, "plugin_failed.html", {"name": installed.spec["name"], "shelf": shelf}, status=500)
    if not running.is_ours(answer.address):
        raise SuspiciousOperation("a plugin only leads to pages of this site")
    away = redirect(answer.address)
    return popups.onward(away) if answer.onward else away
