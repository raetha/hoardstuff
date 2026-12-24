from pathlib import Path

from django.contrib.auth.decorators import login_not_required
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
from hoardstuff.inventory import boxes, copies, identifiers, looks, tags
from hoardstuff.inventory.access import collections_of, shelve, shelves_of
from hoardstuff.inventory.looking_up import may_scan
from hoardstuff.inventory.models import ADDS, CollectionType, Item, Tag
from hoardstuff.inventory.places import Places
from hoardstuff.lending import loans
from hoardstuff.siteconfig import branding

WORKER = Path(__file__).with_name("worker.js")

# ---- do we have this?


@may_scan
def scan(request):
    """What has this code. A tag opens the very thing or place it is on. A product's barcode says whether one is on
    any shelf, and if not, which collections it could go in."""
    asked = request.GET.get("q", "").strip()[: Tag.LONGEST]
    shelves = shelves_of(request.user)
    context = {"small": _has_comics(shelves.values()), "labels": True}
    if not asked:
        return render(request, "scan.html", context)
    tag, places = tags.read(asked), Places(request.user)
    spots, found = tags.holders(request.user, tag, shelves, places)
    if len(spots) + len(found) == 1:
        return redirect("place", spots[0].pk) if spots else redirect("item", found[0].pk)
    code, issues, unknown = identifiers.parse(asked), False, False
    tagged = bool(spots or found)
    if not tagged:
        found, issues = tags.with_barcode(asked, shelves)
    if not found and not tagged and not code:
        # A camera only reads codes. What someone typed can be a title.
        unknown = "scanned" in request.GET or bool(tags.code_in(asked)) or tags.looks_like_one(asked)
        if not unknown:
            return redirect(f"{reverse('search')}?{urlencode({'q': asked})}")
    places.tell(*found)
    copies.tell_whose(request.user, *found)
    boxes.tell(*found)
    loans.tell(request.user, *found)
    context |= {
        "asked": asked, "code": code, "tag": tag, "found": found, "spots": spots, "tagged": tagged,
        "issues": issues, "unknown": unknown,
        "adding": _could_hold(shelves, code or "", tag) if code or unknown else [],
    }  # fmt: skip
    return render(request, "scan.html", context)


def _has_comics(shelves) -> bool:
    """Whether the camera should look for the small barcode of a comic too. That takes a moment longer."""
    return any(shelf.type.lookup == CollectionType.Lookup.COMICS for shelf in shelves)


def _could_hold(shelves: dict, code: str, tag: str) -> list:
    """The collections this person may add it to, the likely ones first: books for an ISBN, comics for a
    barcode with a small one beside it, and the others for anything else. A tag doesn't say what it is on, so it
    only waits for what is added next."""
    fitting = [shelf for shelf in shelves.values() if shelf.role in ADDS]
    for shelf in fitting:
        by_hand = shelf.type.lookup == CollectionType.Lookup.NONE
        address, name = ("item_new", "identifier") if by_hand else ("item_find", "q")
        asked = {name: code} if code else {"tag": tag}
        shelf.adding_href = f"{reverse(address, args=[shelf.pk])}?{urlencode(asked)}"
    Lookup = CollectionType.Lookup
    if not code:
        return fitting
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
@may_scan
def offline(request):
    """Turns the copy on and off, and is what shows the copy: the browser keeps this page with it."""
    return render(request, "offline.html", {"small": _has_comics(collections_of(request.user))})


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
    shelves = shelves_of(request.user)
    things = Item.objects.filter(collection__in=shelves).select_related("owner", "box").order_by("sort_title", "pk")
    things = list(
        things.only(
            "collection_id", "title", "maker", "year", "series", "series_number", "identifier", "data", "copies",
            "cover_color", "owner", "box__title",
        )
    )  # fmt: skip
    shelve(things, shelves)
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
