from urllib.parse import urlencode

from django.contrib import messages
from django.http import Http404, QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from hoardstuff import needs, packages, siteconfig
from hoardstuff.accounts.access import admin_required
from hoardstuff.inventory.access import open_to_change, shelve
from hoardstuff.inventory.finding import Found
from hoardstuff.inventory.models import Item
from hoardstuff.inventory.wording import said
from hoardstuff.plugins import running
from hoardstuff.siteconfig.views import rows, save_rows

from . import fetching, keeping, looking, lookups, on, phrases, shown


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


def _asked_for(request) -> list[fetching.Model]:
    """The models that someone is about to turn on."""

    def given(key: str) -> str:
        return siteconfig.get(key) if siteconfig.OPTIONS[key].pinned else request.POST.get(key, "")

    size = given("keywords_model")
    size = size if size in fetching.models() else siteconfig.get("keywords_model")
    if not siteconfig.on(given("keywords")):
        return []
    return [fetching.models()[size], *([fetching.readers()[size]] if siteconfig.on(given("picture_search")) else [])]


def _short_of(models: list[fetching.Model]) -> str:
    """How much free space they need, when there isn't that much."""
    models = [model for model in models if not model.file_here.exists()]
    needed = sum(model.needs.during - model.have for model in models) - needs.SPARE * max(len(models) - 1, 0)
    return needs.size(needed) if models and needs.room() < needed else ""


def _rows(models: dict[str, fetching.Model]) -> list[dict]:
    names = {"small": _("Small"), "medium": _("Medium"), "large": _("Large")}
    return [{"name": names[key], "needs": one.needs.said, "fits": one.fits()} for key, one in models.items()]


def _told(model: fetching.Model) -> dict:
    """How far a download is."""
    return {
        "ready": fetching.ready(model), "percent": fetching.percent(model), "problem": fetching.problem(model),
        "waits": fetching.waits(model),
    }  # fmt: skip


@never_cache
@admin_required
def settings(request):
    if not running.sight():
        raise Http404
    if request.method == "POST":
        if request.POST.get("action") == "again":
            fetching.retry()
        elif short := _short_of(_asked_for(request)):
            messages.error(
                request,
                _("Nothing was saved: that needs %(needed)s of free space to set up, and there is %(free)s.")
                % {"needed": short, "free": needs.size(needs.room(), up=False)},
            )
        else:
            save_rows(request, "keywords")
            messages.success(request, _("Saved."))
        return redirect("keywords")
    total = looking.pictures().count()
    page = {
        "rows": rows("keywords"), "on": on(), "total": total, "free": needs.size(needs.room(), up=False),
        "needs": _rows(fetching.models()), "phrase_needs": _rows(fetching.readers()),
        "kinds": [said(one.spec["name"]) for one in packages.COLLECTIONS if one.lookup in lookups()],
    }  # fmt: skip
    if page["on"]:
        page |= _told(fetching.chosen())
        page["done"] = total - looking.waiting().count()
        page["under_way"] = not page["problem"] and (not page["ready"] or page["done"] < total)
    if phrases.on():
        page["phrases"] = _told(fetching.reader())
        page["under_way"] |= not page["phrases"]["ready"] and not page["phrases"]["problem"]
    return render(request, "keywords.html", page)


@never_cache
def pictures(request):
    """The things whose pictures look like a phrase. The search page asks for them once it is there itself, since a
    small machine takes some seconds to read a phrase."""
    phrase = request.GET.get("q", "").strip()
    if not phrases.can_find(phrase):
        raise Http404
    listed = Found(request.user, QueryDict(urlencode({"q": phrase})))  # above it on the search page
    shelves = listed.shelves
    sure, perhaps = phrases.find(request.user, phrase, without={item.pk for item in listed.items})
    items = Item.objects.filter(collection__in=shelves).select_related("box", "owner").in_bulk([*sure, *perhaps])
    sure, perhaps = (list(shelve((items[one] for one in some if one in items), shelves)) for some in (sure, perhaps))
    template = "_looks_like.html" if "X-Part" in request.headers else "looks_like.html"
    return render(request, template, {"sure": sure, "perhaps": perhaps, "phrase": phrase, "others": bool(listed.items)})
