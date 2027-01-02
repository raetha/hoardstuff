"""Looking something up for a page: what someone typed, what the sources found for it, and the result they picked."""

import re
from dataclasses import replace
from urllib.parse import urlencode

from django.conf import settings
from django.http import Http404
from django.urls import reverse
from django.utils.csp import CSP
from django.utils.translation import gettext as _
from django.views.decorators.csp import csp_override

from hoardstuff import lookup, packages
from hoardstuff.lookup import by_picture
from hoardstuff.plugins import fetched, recognizing, running

from . import identifiers, seasons
from .models import ADDS


def may_scan(view):
    """Lets the page run the barcode reader, which is WebAssembly, and nothing else that isn't allowed already."""
    return csp_override(settings.SECURE_CSP | {"script-src": [CSP.SELF, CSP.WASM_UNSAFE_EVAL]})(view)


def _words(asked) -> lookup.Words:
    typed = {name: asked.get(name, "").strip()[:200] for name in ("q", "title", "maker", "publisher", "year", "number")}
    year = int(typed["year"]) if re.fullmatch(r"[12]\d{3}", typed["year"], re.ASCII) else None
    return lookup.Words(typed["q"], typed["title"], typed["maker"], typed["publisher"], year, typed["number"])


def _page(asked) -> int:
    asked = asked.get("page", "")
    return max(1, min(int(asked), 50)) if re.fullmatch(r"\d{1,3}", asked, re.ASCII) else 1


def answer(asked, kind: str):
    """What someone typed, and what was found for it, or None when nothing is asked yet. *asked* is what the page was
    sent, and *kind* a type's `lookup`."""
    words, page, result = _words(asked), _page(asked), None
    camera = running.camera_of(packages.plugins_of(kind))
    guesses = recognizing.parse(asked.get("picture", "")) if camera else []
    if "editions" in asked:
        result = lookup.editions(unsigned(asked["editions"]), words, page)
    elif guesses:
        result = by_picture.pictured(fetched.known(camera), guesses)
        likeliest, _mark, told = asked.get("closer", "")[:4000].partition(":")
        if re.fullmatch(r"\d", likeliest, re.ASCII):
            told_by, order, foil, *_rest = [*told.split(":"), "", ""]
            by_picture.closer(result, order.split(","), int(likeliest), told_by, foil)
    elif words:
        result = lookup.find(kind, words, page, source=asked.get("from", ""))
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


def belongs_elsewhere(result, kind, shelves: dict) -> bool:
    """Whether a barcode may well be on something that isn't of this type, so that people are led to the scanner that
    finds the right collection."""
    if result.candidates and not (result.sold_as and kind.lookup not in (*result.sold_as, "barcode")):
        return False
    # One that asks the same sources knows no more.
    others = any(shelf.role in ADDS and shelf.type.lookup != kind.lookup for shelf in shelves.values())
    return others or bool(result.sold_as)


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
    found = unsigned(request.POST.get("candidate", ""))
    if found.show and (ticked := request.POST.getlist("season")):
        try:
            return found.with_seasons(seasons.parse(ticked))
        except seasons.BadSeasons as exc:
            raise Http404 from exc
    return found


def unsigned(value: str) -> lookup.Candidate:
    try:
        return lookup.Candidate.unsign(value)
    except lookup.BadCandidate as exc:
        raise Http404(_("This result is too old. Search again.")) from exc


def could_hold(shelves: dict, code: str, tag: str) -> list:
    """The collections this person may add it to, the likely ones first: books for an ISBN, comics for a
    barcode with a small one beside it, and the others for anything else. A tag doesn't say what it is on, so it
    only waits for what is added next."""
    fitting = [shelf for shelf in shelves.values() if shelf.role in ADDS]
    for shelf in fitting:
        address, name = ("item_new", "identifier") if shelf.type.by_hand else ("item_find", "q")
        asked = {name: code} if code else {"tag": tag}
        shelf.adding_href = f"{reverse(address, args=[shelf.pk])}?{urlencode(asked)}"
    if not code:
        return fitting
    if len(code) > 13:
        return sorted(fitting, key=lambda shelf: not shelf.type.has.issues)
    isbn = identifiers.is_isbn(code)
    return sorted(fitting, key=lambda shelf: shelf.type.has.isbn != isbn)
