"""The steps of putting a backup back in the browser, for the Backups page and for the setup of a new server.

Each of those has a page where a backup is chosen (*back*) and one for what comes after that (*here*), and has asked
already whether someone may do this. *by* is who it is, or nothing on a server without accounts."""

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _

from . import Failed, asking, every, folder


def named(name: str):
    return next((one for one in every() if one.name == name), None)


def choices() -> dict:
    """What a page needs to offer the backups there are, and to take in another."""
    return {
        "backups": every(),
        "folder": folder(),
        "possible": asking.possible(),
        "files": asking.files(),
        "room": asking.room(),
    }


def _refused() -> str:
    """Why nothing can be put back now, or nothing."""
    if not asking.possible():
        return _("HoardStuff can't restart itself here. Use the command.")
    if asking.busy():
        return _("Another backup is being put back already.")
    return ""


def take_in(request, by: str, *, here: str, back: str):
    """Starts on a file from someone's computer. BodyLimitMiddleware let it in."""
    file = request.FILES.get("file")
    if getattr(request, "no_room", False):
        problem = _("There isn't enough room on the server's disk for this file.")
    else:
        problem = _refused() or ("" if file else _("Choose a file first."))
    if problem:
        messages.error(request, problem)
        return redirect(back)
    asking.take(file, by)
    return redirect(here)


def _choose(request, by: str, *, here: str, back: str):
    if problem := _refused():
        messages.error(request, problem)
        return redirect(back)
    if "name" in request.POST:
        backup = named(request.POST["name"])
        source = backup and backup.path
    else:
        name = request.POST["file"]
        source = folder() / name if name in asking.files() else None
    if source is None:
        raise Http404
    asking.stop()
    asking.choose(source, by)
    return redirect(here)


def closing(request, *, back: str, new: bool = False):
    """Waits until HoardStuff is there again, and then opens *back*. 503 tells closed.js to go on waiting."""
    return render(request, "backup_closing.html", {"next": back, "new": new}, status=503)


def go_on(request, by: str, *, here: str, back: str, template: str, **about):
    """From choosing a backup to HoardStuff starting again with it."""
    now = asking.now()
    step, problem = now.get("step"), ""
    if request.method == "POST":
        if "name" in request.POST or "file" in request.POST:
            return _choose(request, by, here=here, back=back)
        if "stop" in request.POST:
            asking.stop()
            return redirect(back)
        if step == "locked" and "password" in request.POST:
            try:
                asking.unlock(request.POST["password"])
                return redirect(here)
            except (Failed, OSError) as error:
                problem = str(error)
        elif step == "ready" and "sure" not in request.POST:
            problem = _("Tick the box first.")
        elif step == "ready" and not _refused() and asking.go(request.POST.get("key", ""), by, "code" in request.POST):
            step = "go"
        else:
            return redirect(here)
    if step == "go":
        return closing(request, back=back, new=not by)
    if step not in ("locked", "opening", "ready"):
        return redirect(back)
    about |= {"step": step, "found": now, "problem": problem, "code_too": "code" in request.POST}
    return render(request, template, about, status=400 if problem else 200)
