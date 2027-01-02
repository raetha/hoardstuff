"""The page that adds a photo of one copy of a card, and the photo that comes along with a scanned one."""

import logging

from django.http import Http404
from django.shortcuts import redirect, render

from hoardstuff.actions import Refused

from . import card_photos, covers, cutting_actions, history, looks
from .access import open_to_change
from .forms import CopyPhotoForm

log = logging.getLogger(__name__)


def copy_photo(request, pk):
    """Adds a photo of one copy. Out of several that are counted, that one becomes a copy of its own."""
    thing = open_to_change(request.user, pk)
    if not thing.collection.type.has.one_card:
        raise Http404
    several = thing.copies > 1 and not thing.box_id
    full = not several and thing.pictures.count() >= covers.MOST
    form = CopyPhotoForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and not full and form.is_valid():
        try:
            did = cutting_actions.photo_of_copy(request.user, pk, form)
        except Refused as no:
            form.add_error("picture", no.says)
        else:
            history.tell(request, did.says, did.done)
            return redirect("item", did.thing.pk)
    context = {
        "item": thing, "shelf": thing.collection, "wall_style": looks.wall_style(thing.collection.wall), "form": form,
        "several": several, "full": full, "most": covers.MOST,
        "published": card_photos.published(thing),
    }  # fmt: skip
    return render(request, "copy_photo.html", context)


def scanned(request, shelf):
    """The photo that came along with a card someone scanned, which their phone has cut out already. A card without its
    photo is still worth adding, so one that can't be read is left out."""
    given = request.FILES.get("photo")
    if not given or given.size > covers.MAX_BYTES or not shelf.type.has.one_card:
        return None
    try:
        return covers.read(given.read(), least=60)
    except covers.BadPicture as exc:
        log.info("the photo of a scanned card was left out: %s", exc)
        return None
