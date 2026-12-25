import logging

from django.contrib import messages
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from hoardstuff import siteconfig
from hoardstuff.accounts.access import admin_required, confirm_and_redo, confirm_first
from hoardstuff.accounts.models import User
from hoardstuff.asked import number
from hoardstuff.inventory.models import Item

from . import Failed, asking, every, folder, locking, making, schedule, zipped

log = logging.getLogger(__name__)
KEYS = ("backup_every", "backup_hour", "backup_keep")
SHORTEST = 10  # characters in a password for a download, which can be guessed at for years


def _save(request) -> str:
    """Saves when to make them, or says what is wrong."""
    found = {}
    for key in KEYS:
        option = siteconfig.OPTIONS[key]
        if option.pinned or key not in request.POST:
            continue
        found[key] = request.POST[key].strip()
        if option.choices and found[key] not in dict(option.choices):
            return _("Choose one of the options.")
    keep = found.get("backup_keep", "1")
    if not 1 <= number(keep) <= 365:
        return _("Keep between 1 and 365 backups.")
    for key, value in found.items():
        siteconfig.save(key, value)
    return ""


def _named(name: str):
    return next((one for one in every() if one.name == name), None)


@never_cache
@admin_required
@confirm_first(back="backups")
def backups(request):
    restoring = asking.now()
    if restoring.get("step") in ("opening", "go"):
        return redirect("backup_restore")
    if request.method == "POST":
        if request.POST.get("action") == "now":
            if not schedule.under_way():
                schedule.start(asked=True)
        elif request.POST.get("action") == "seen":
            asking.stop()
        elif wrong := _save(request):
            messages.error(request, wrong)
        else:
            messages.success(request, _("Saved."))
        return redirect("backups")
    current = siteconfig.values()
    return render(
        request,
        "backups.html",
        {
            "options": [{"option": siteconfig.OPTIONS[key], "value": current[key]} for key in KEYS],
            "fixed": all(siteconfig.OPTIONS[key].pinned for key in KEYS),
            "backups": every(),
            "folder": folder(),
            "beside": making.beside_the_data(),
            "under_way": schedule.under_way(),
            "backup_worry": schedule.worry(),
            "restoring": restoring,
            "before": asking.before(),
            "possible": asking.possible(),
            "files": asking.files(),
            "room": asking.room(),
        },
    )


@never_cache
@sensitive_post_parameters()
@admin_required
@confirm_first(back="backups")
def download(request, name):
    backup = _named(name)
    if backup is None:
        raise Http404
    password = request.POST.get("password", "")
    problem = ""
    if password and len(password) < SHORTEST:
        problem = _("Use at least %(count)s characters.") % {"count": SHORTEST}
    elif password != request.POST.get("again", ""):
        problem = _("The two passwords aren't the same.")
    if request.method != "POST" or problem:
        about = {"backup": backup, "problem": problem, "shortest": SHORTEST}
        return render(request, "backup_download.html", about, status=400 if problem else 200)
    log.warning("%r downloads the backup %s from %s", request.user.username, name, request.META.get("REMOTE_ADDR"))
    content, ending, kind = zipped(backup), ".zip", "application/zip"
    if password:
        content, ending = locking.lock(content, password), f".zip{locking.ENDING}"
        kind = "application/octet-stream"
    headers = {"Content-Disposition": f'attachment; filename="{name}{ending}"', "Cache-Control": "no-store"}
    return StreamingHttpResponse(content, content_type=kind, headers=headers)


def _refused() -> str:
    """Why nothing can be put back now, or nothing."""
    if not asking.possible():
        return _("HoardStuff can't restart itself here. Use the command.")
    if asking.busy():
        return _("Another backup is being put back already.")
    return ""


@admin_required
@require_POST
def send(request):
    """Takes in a backup from someone's computer. BodyLimitMiddleware asked whether they may, before it came in."""
    if not getattr(request, "may_send_backup", False):
        return confirm_and_redo(request, "backups")
    file = request.FILES.get("file")
    if getattr(request, "no_room", False):
        problem = _("There isn't enough room on the server's disk for this file.")
    else:
        problem = _refused() or ("" if file else _("Choose a file first."))
    if problem:
        messages.error(request, problem)
        return redirect("backups")
    log.warning("%r sent a backup from %s", request.user.username, request.META.get("REMOTE_ADDR"))
    asking.take(file, str(request.user))
    return redirect("backup_restore")


@never_cache
@sensitive_post_parameters()
@admin_required
@confirm_first(back="backups")
def restore(request):
    """From choosing a backup to HoardStuff starting again with it."""
    now = asking.now()
    step, problem = now.get("step"), ""
    if request.method == "POST":
        if "name" in request.POST or "file" in request.POST:
            return _choose(request)
        if "stop" in request.POST:
            asking.stop()
            return redirect("backups")
        if step == "locked" and "password" in request.POST:
            try:
                asking.unlock(request.POST["password"])
                return redirect("backup_restore")
            except (Failed, OSError) as error:
                problem = str(error)
        elif step == "ready" and "sure" not in request.POST:
            problem = _("Tick the box first.")
        elif step == "ready" and not _refused() and asking.go(request.POST.get("key", ""), str(request.user)):
            step = "go"
        else:
            return redirect("backup_restore")
    if step not in ("locked", "opening", "ready", "go"):
        return redirect("backups")
    about = {
        "step": step,
        "found": now,
        "problem": problem,
        "things": Item.everything.count(),
        "people": User.objects.count(),
    }
    # 503 tells closed.js to go on waiting.
    status = 503 if step == "go" else 400 if problem else 200
    return render(request, "backup_closing.html" if step == "go" else "backup_restore.html", about, status=status)


def _choose(request):
    if problem := _refused():
        messages.error(request, problem)
        return redirect("backups")
    if "name" in request.POST:
        backup = _named(request.POST["name"])
        source = backup and backup.path
    else:
        name = request.POST["file"]
        source = folder() / name if name in asking.files() else None
    if source is None:
        raise Http404
    asking.stop()
    asking.choose(source, str(request.user))
    return redirect("backup_restore")
