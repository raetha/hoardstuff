import logging

from django.contrib import messages
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from hoardstuff import siteconfig
from hoardstuff.accounts.access import admin_required, confirm_first

from . import every, folder, making, schedule, zipped

log = logging.getLogger(__name__)
KEYS = ("backup_every", "backup_hour", "backup_keep")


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
    if not keep.isdecimal() or not 1 <= int(keep) <= 365:
        return _("Keep between 1 and 365 backups.")
    for key, value in found.items():
        siteconfig.save(key, value)
    return ""


@never_cache
@admin_required
@confirm_first(back="backups")
def backups(request):
    if request.method == "POST":
        if request.POST.get("action") == "now":
            if not schedule.under_way():
                schedule.start(asked=True)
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
        },
    )


@admin_required
@confirm_first(back="backups")
@require_POST
def download(request, name):
    backup = next((one for one in every() if one.name == name), None)
    if backup is None:
        raise Http404
    log.warning("%r downloads the backup %s from %s", request.user.username, name, request.META.get("REMOTE_ADDR"))
    headers = {"Content-Disposition": f'attachment; filename="{name}.zip"', "Cache-Control": "no-store"}
    return StreamingHttpResponse(zipped(backup), content_type="application/zip", headers=headers)
