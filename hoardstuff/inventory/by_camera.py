"""Recognizing something that someone holds in front of the camera. How, only its plugin knows."""

from django.http import Http404, JsonResponse
from django.views.decorators.cache import never_cache

from hoardstuff import lookup
from hoardstuff.lookup import by_picture
from hoardstuff.plugins import fetched, recognizing, running


def _printed(on: recognizing.Printed | None = None, its: str = "") -> dict:
    on = on or recognizing.Printed()
    return {
        "code": on.set_code,
        "number": on.number,
        "year": int(on.year) if on.year.isdecimal() else None,
        "print": its,
    }


def _to_read(source: str, camera: running.Installed) -> dict:
    """How the phone reads the small print of a card, with the address of the file that it says."""
    about = lookup.small_print(source)
    return about | {"early": camera.file(about["early"])} if "early" in about else about


@never_cache
def seen(request, plugin: str):
    """Whether it is clear which card the camera sees. The page then asks for its printings, which the plugin's script
    compares with what it sees, and then what that found."""
    camera = running.camera_of({plugin})
    if not camera:
        raise Http404
    known = fetched.known(camera)
    if not known:
        for file in fetched.files_of(camera):
            file.ask_soon()
        return JsonResponse({"ready": False, "sure": False})
    guesses = recognizing.parse(request.GET.get("picture", ""))
    if guesses and "printings" in request.GET:
        result = by_picture.pictured(known, guesses)
        listed = by_picture.printings(result)
        printed = known.printed(listed[0].source, {one.source_id for one in listed}) if listed else {}
        about = _to_read(listed[0].source, camera) if listed else {}
        found = [
            {"id": one.source_id, "set": lookup.set_of(one), "picture": one.cover_url or one.cover_full}
            | _printed(*printed.get(one.source_id, ()))
            for one in listed
        ]
        return JsonResponse({"ready": True, "guess": result.guess, "printings": found, "smallPrint": about})
    if guesses and "near" in request.GET:
        return JsonResponse({"ready": True, "near": by_picture.could_be(known, guesses)})
    near = known.nearest(guesses, 1)
    return JsonResponse({"ready": True, "sure": bool(near) and near[0].off <= known.sure})
