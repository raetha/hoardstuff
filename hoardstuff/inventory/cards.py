"""Recognizing a card that someone holds in front of the camera. How is in lookup/pictures.py."""

import logging

from django.core.cache import cache
from django.http import JsonResponse
from django.views.decorators.cache import never_cache

from hoardstuff import jobs, lookup
from hoardstuff.lookup import SourceError, pictures

from . import features
from .models import Collection

log = logging.getLogger(__name__)
WAIT = 10 * 60  # seconds before a page asks for the list again


def _fetch() -> None:
    try:
        pictures.fetch()
    except (SourceError, OSError) as exc:
        log.warning("the list of card pictures was not fetched: %s", exc)


@jobs.every(minutes=60)
def fetch_card_pictures() -> None:
    """New cards come out all the time. A server where nobody collects cards never asks for the list."""
    if pictures.due() and Collection.objects.filter(type__lookup__in=features.looked_up_as("recognized")).exists():
        _fetch()


def _printed(on: pictures.Printed | None = None, its: str = "") -> dict:
    on = on or pictures.Printed()
    return {
        "code": on.set_code,
        "number": on.number,
        "year": int(on.year) if on.year.isdecimal() else None,
        "print": its,
    }


@never_cache
def seen(request):
    """Whether it is clear which card the camera sees. The page then asks for its printings, which it compares with
    what it sees (static/edition.js), and then what that found."""
    known = pictures.known()
    if not known:
        if cache.add("card-pictures", 1, WAIT):
            jobs.soon(_fetch)
        return JsonResponse({"ready": False, "sure": False})
    guesses = pictures.parse(request.GET.get("picture", ""))
    if guesses and "printings" in request.GET:
        result = lookup.pictured(guesses)
        listed = lookup.printings(result)
        printed = known.printed(listed[0].source, {one.source_id for one in listed}) if listed else {}
        about = lookup.small_print(listed[0].source) if listed else {}
        found = [
            {"id": one.source_id, "set": lookup.set_of(one), "picture": one.cover_url or one.cover_full}
            | _printed(*printed.get(one.source_id, ()))
            for one in listed
        ]
        return JsonResponse({"ready": True, "guess": result.guess, "printings": found, "smallPrint": about})
    if guesses and "near" in request.GET:
        return JsonResponse({"ready": True, "near": lookup.could_be(guesses)})
    near = known.nearest(guesses, 1)
    return JsonResponse({"ready": True, "sure": bool(near) and near[0].off <= pictures.SURE})
