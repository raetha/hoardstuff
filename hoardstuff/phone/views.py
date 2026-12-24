from pathlib import Path

from django.contrib.auth.decorators import login_not_required
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils.http import urlencode
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache

from hoardstuff import languages, siteconfig
from hoardstuff.accounts import two_step
from hoardstuff.inventory import boxes, copies, finding_views, identifiers, labels, looks
from hoardstuff.inventory.models import ADDS, CollectionType, Item
from hoardstuff.inventory.places import Places
from hoardstuff.inventory.views import _collections, _scans
from hoardstuff.lending import loans
from hoardstuff.siteconfig import branding

WORKER = Path(__file__).with_name("worker.js")

# ---- do we have this?


@_scans
def scan(request):
    """Whether a barcode is on any shelf, and if not, which collections it could go in. A place's label opens
    the place."""
    asked = request.GET.get("q", "").strip()[:200]
    shelves = {shelf.pk: shelf for shelf in _collections(request.user)}
    small = _has_comics(shelves.values())
    if not asked:
        return render(request, "scan.html", {"small": small, "labels": True})
    if label := labels.code_in(asked):
        return redirect("at", label)
    code = identifiers.parse(asked)
    things = Item.objects.filter(collection__in=shelves).select_related("owner", "box").order_by("sort_title", "pk")
    found = list(things.filter(identifier=code or asked)[: finding_views.MOST])
    issues = False
    if not found and small and code and len(code) in (12, 13) and not identifiers.is_isbn(code):
        # Without the small barcode it says which comic it is, but not which issue.
        with_small = Q(identifier__regex=rf"^{code}([0-9]{{2}}|[0-9]{{5}})$")
        found = list(things.filter(with_small)[: finding_views.MOST])
        issues = bool(found)
    if not found and not code:  # a title, most likely
        return redirect(f"{reverse('search')}?{urlencode({'q': asked})}")
    for item in found:
        item.collection = shelves[item.collection_id]
    Places(request.user).tell(*found)
    copies.tell_whose(request.user, *found)
    boxes.tell(*found)
    loans.tell(request.user, *found)
    adding = _could_hold(request.user, code) if code else []
    context = {"asked": asked, "code": code, "found": found, "issues": issues, "adding": adding}
    context |= {"small": small, "labels": True}
    return render(request, "scan.html", context)


def _has_comics(shelves) -> bool:
    """Whether the camera should look for the small barcode of a comic too. That takes a moment longer."""
    return any(shelf.type.lookup == CollectionType.Lookup.COMICS for shelf in shelves)


def _could_hold(user, code: str) -> list:
    """The collections this person may add it to, the likely ones first: books for an ISBN, comics for a
    barcode with a small one beside it, and the others for anything else."""
    fitting = [shelf for shelf in finding_views._shelves(user).values() if shelf.role_of(user) in ADDS]
    for shelf in fitting:
        by_hand = shelf.type.lookup == CollectionType.Lookup.NONE
        address, name = ("item_new", "identifier") if by_hand else ("item_find", "q")
        shelf.adding_href = f"{reverse(address, args=[shelf.pk])}?{urlencode({name: code})}"
    Lookup = CollectionType.Lookup
    if len(code) > 13:
        return sorted(fitting, key=lambda shelf: shelf.type.lookup != Lookup.COMICS)
    isbn = identifiers.is_isbn(code)
    return sorted(fitting, key=lambda shelf: (shelf.type.lookup == Lookup.BOOKS) != isbn)


# ---- installing it


@login_not_required
def manifest(request):
    """Tells a phone what to call it and which icon it gets. The sign-in page has it too, so it says nothing
    about anyone."""
    current = siteconfig.values()
    logo = current["light_logo"] or current["dark_logo"]
    if logo:
        whole = masked = reverse("logo", args=[f"{logo}-app"])
    else:
        whole, masked = static("app-icon.png"), static("app-icon-masked.png")
    color = branding.bar_color(current)
    about = {
        "id": "/",
        "name": current["site_name"],
        "short_name": current["site_name"],
        "start_url": reverse("home"),
        "scope": "/",
        "display": "standalone",
        "background_color": color,
        "theme_color": color,
        "icons": [
            {"src": whole, "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": masked, "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [{"name": _("Scan a barcode"), "url": reverse("scan")}],
    }
    return JsonResponse(about, content_type="application/manifest+json")


# ---- the offline copy


@login_not_required
def worker(request):
    """The script that answers for the server when it can't be reached. A browser only lets one look after every
    page if it comes from the top of the site, so it isn't with the other static files."""
    headers = {"Cache-Control": "no-cache"}
    return HttpResponse(WORKER.read_text(), content_type="text/javascript; charset=utf-8", headers=headers)


@never_cache
@_scans
def offline(request):
    """Turns the copy on and off, and is what shows the copy: the browser keeps this page with it."""
    return render(request, "offline.html", {"small": _has_comics(_collections(request.user))})


@login_not_required
@never_cache
def offline_copy(request):
    """Everything this person can see, for a browser to keep.

    It could end up in someone else's hands, so it only has what everyone who can open a collection sees: never
    places, prices, notes, loans or private fields. A 401 tells the browser to throw its copy away, so nothing
    else may answer with one."""
    if not request.user.is_authenticated:
        return JsonResponse({"signed_in": False}, status=401)
    if two_step.must_add(request):  # TwoStepMiddleware lets every page through that is for anyone
        return JsonResponse({"signed_in": True}, status=403)
    shelves = finding_views._shelves(request.user)
    things = Item.objects.filter(collection__in=shelves).select_related("owner", "box").order_by("sort_title", "pk")
    things = list(
        things.only(
            "collection_id", "title", "maker", "year", "series", "series_number", "identifier", "data", "copies",
            "cover_color", "owner", "box__title",
        )
    )  # fmt: skip
    for item in things:
        item.collection = shelves[item.collection_id]
    copies.tell_whose(request.user, *things)
    numbers = {pk: number for number, pk in enumerate(shelves)}
    return JsonResponse(
        {
            "person": request.user.pk,
            "files": _files(),
            "shelves": [shelf.name for shelf in shelves.values()],
            "things": [
                {
                    "title": item.called, "maker": item.maker, "year": item.year, "kind": item.kind_value,
                    "series": f"{item.series} {item.series_number}".strip() if item.series else "",
                    "code": item.identifier, "in": numbers[item.collection_id], "whose": item.whose,
                    "copies": item.copies, "box": item.box.title if item.box_id else "",
                    "color": item.cover_color or looks.SPINES[item.seed % len(looks.SPINES)],
                }
                for item in things
            ],
        }
    )  # fmt: skip


FILES = (
    "app.css", "popup.js", "app.js", "keep.js", "offline.js", "scan.js", "icon.svg",
    "vendor/zxing-wasm/reader.js", "vendor/zxing-wasm/reader.wasm",
    "fonts/sofia-sans-latin-wght-normal.woff2", "fonts/sofia-sans-latin-ext-wght-normal.woff2",
    "fonts/sofia-sans-extra-condensed-latin-wght-normal.woff2",
    "fonts/sofia-sans-extra-condensed-latin-ext-wght-normal.woff2",
)  # fmt: skip


def _files() -> list[str]:
    """What the page needs to work without the server."""
    logos = branding.look(None, siteconfig.values())["logos"] or {}
    words = [reverse("words", args=[language])] if (language := get_language()) != languages.OURS else []
    return [static(name) for name in FILES] + words + sorted({f"{address}.png" for address in logos.values()})
