"""Looking something up for a page: what someone typed, what the sources found for it, and the result they picked."""

import re
from dataclasses import replace

from django.conf import settings
from django.http import Http404
from django.utils.csp import CSP
from django.utils.translation import gettext as _
from django.views.decorators.csp import csp_override

from hoardstuff import lookup, packages
from hoardstuff.lookup import by_picture
from hoardstuff.plugins import fetched, recognizing, running

from . import seasons


def may_scan(view):
    """Lets the page run the barcode reader, which is WebAssembly, and nothing else that isn't allowed already."""
    return csp_override(settings.SECURE_CSP | {"script-src": [CSP.SELF, CSP.WASM_UNSAFE_EVAL]})(view)


def _words(request) -> lookup.Words:
    typed = {
        name: request.GET.get(name, "").strip()[:200] for name in ("q", "title", "maker", "publisher", "year", "number")
    }
    year = int(typed["year"]) if re.fullmatch(r"[12]\d{3}", typed["year"], re.ASCII) else None
    return lookup.Words(typed["q"], typed["title"], typed["maker"], typed["publisher"], year, typed["number"])


def _page(request) -> int:
    asked = request.GET.get("page", "")
    return max(1, min(int(asked), 50)) if re.fullmatch(r"\d{1,3}", asked, re.ASCII) else 1


def answer(request, kind: str):
    """What someone typed, and what was found for it, or None when nothing is asked yet. *kind* is a type's `lookup`."""
    words, page, result = _words(request), _page(request), None
    camera = running.camera_of(packages.plugins_of(kind))
    guesses = recognizing.parse(request.GET.get("picture", "")) if camera else []
    if "editions" in request.GET:
        result = lookup.editions(_unsigned(request.GET["editions"]), words, page)
    elif guesses:
        result = by_picture.pictured(fetched.known(camera), guesses)
        likeliest, _mark, told = request.GET.get("closer", "")[:4000].partition(":")
        if re.fullmatch(r"\d", likeliest, re.ASCII):
            told_by, order, foil, *_rest = [*told.split(":"), "", ""]
            by_picture.closer(result, order.split(","), int(likeliest), told_by, foil)
    elif words:
        result = lookup.find(kind, words, page, source=request.GET.get("from", ""))
    if result and result.seasons:
        # Each season of a series as a set of its own, to see which ones someone has.
        result.seasons = [
            {"set": replace(result.of.with_seasons([str(number)]), year=year), "number": str(number), "year": year}
            for number, year in result.seasons.items()
        ]
    return words, result


def all_of(result) -> list[lookup.Candidate]:
    """Everything on the page of a result that someone may have already."""
    return [*result.candidates, *(season["set"] for season in result.seasons or ())]


def own_first(result) -> None:
    """Of the printings that look like a card, the one someone has already is the likeliest to turn up again."""
    if result.candidates:
        title = result.candidates[0].title
        # What the card itself says counts for more.
        among = result.likeliest or len(result.candidates)
        first = sorted(result.candidates[:among], key=lambda found: not (found.title == title and found.owned))
        result.candidates[:among] = first


def picked(request) -> lookup.Candidate:
    """The result someone picked, with the seasons they ticked. It is signed, so it is one this server found."""
    found = _unsigned(request.POST.get("candidate", ""))
    if found.show and (ticked := request.POST.getlist("season")):
        try:
            return found.with_seasons(seasons.parse(ticked))
        except seasons.BadSeasons as exc:
            raise Http404 from exc
    return found


def _unsigned(value: str) -> lookup.Candidate:
    try:
        return lookup.Candidate.unsign(value)
    except lookup.BadCandidate as exc:
        raise Http404(_("This result is too old. Search again.")) from exc
