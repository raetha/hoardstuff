from urllib.parse import urlencode

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from hoardstuff import needs, siteconfig
from hoardstuff.accounts.access import admin_required
from hoardstuff.inventory.access import open_to_change
from hoardstuff.siteconfig.views import rows, save_rows

from . import fetching, keeping, looking, on
from .words import shown


def of_item(item, *, can_edit: bool) -> dict:
    """What a thing's own page needs. Public pages and lists never get it."""
    row = getattr(item, "keywords", None) if on() else None
    if not row:
        return {}
    search = reverse("search")
    return {
        "keywords": [(key, shown(key), f"{search}?{urlencode({'seen': key.casefold()})}") for key in row.listed],
        "keywords_dropped": [(key, shown(key)) for key in row.dropped] if can_edit else [],
    }


@require_POST
def item_keywords(request, pk):
    item = open_to_change(request.user, pk)
    if word := request.POST.get("drop"):
        keeping.drop(item, word)
    elif word := request.POST.get("back"):
        keeping.bring_back(item, word)
    return redirect(reverse("item", args=[pk]) + "#keywords")


def _asked_for(request) -> fetching.Model:
    given = request.POST.get("keywords_model", "")
    pinned = siteconfig.OPTIONS["keywords_model"].pinned
    return fetching.chosen() if pinned or given not in fetching.MODELS else fetching.MODELS[given]


@never_cache
@admin_required
def settings(request):
    if request.method == "POST":
        if request.POST.get("action") == "again":
            fetching.retry()
        elif "keywords" in request.POST and not (model := _asked_for(request)).fits():
            messages.error(
                request,
                _("Nothing was saved: that model needs %(needed)s of free space to set up, and there is %(free)s.")
                % {"needed": model.needs.said["during"], "free": needs.size(needs.room(), up=False)},
            )
        else:
            save_rows(request, "keywords")
            messages.success(request, _("Saved."))
        return redirect("keywords")
    total = looking.pictures().count()
    page = {"rows": rows("keywords"), "on": on(), "ready": fetching.ready(), "total": total}
    names = {"small": _("Small"), "medium": _("Medium"), "large": _("Large")}
    page["needs"] = [
        {"name": names[key], "needs": one.needs.said, "fits": one.fits()} for key, one in fetching.MODELS.items()
    ]
    page["free"] = needs.size(needs.room(), up=False)
    if page["on"]:
        page |= {"percent": fetching.percent(), "problem": fetching.problem(), "waits": fetching.waits()}
        page["done"] = total - looking.waiting().count()
        page["under_way"] = not page["problem"] and (not page["ready"] or page["done"] < total)
    return render(request, "keywords.html", page)
