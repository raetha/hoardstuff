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

from . import asking, locking, making, schedule, stepping, zipped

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
            "beside": making.beside_the_data(),
            "under_way": schedule.under_way(),
            "backup_worry": schedule.worry(),
            "restoring": restoring,
            "before": asking.before(),
            "aside": asking.aside(),
            **stepping.choices(),
        },
    )


@never_cache
@sensitive_post_parameters()
@admin_required
@confirm_first(back="backups")
def download(request, name):
    backup = stepping.named(name)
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


@admin_required
@require_POST
def send(request):
    """Takes in a backup from someone's computer. BodyLimitMiddleware asked whether they may, before it came in."""
    if not getattr(request, "may_send_backup", False):
        return confirm_and_redo(request, "backups")
    return stepping.take_in(request, str(request.user), here="backup_restore", back="backups")


@never_cache
@sensitive_post_parameters()
@admin_required
@confirm_first(back="backups")
def restore(request):
    return stepping.go_on(
        request, str(request.user), here="backup_restore", back="backups", template="backup_restore.html",
        things=Item.everything.count(), people=User.objects.count(),
    )  # fmt: skip
