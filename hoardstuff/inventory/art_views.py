"""Cutting art out of a photo of it: only the image, and the image with its frame. Both are ordinary pictures of the
thing. Where the edges seem to be, artwork.py finds, and the page lets people put it right."""

from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from hoardstuff.actions import Refused

from . import artwork, covers, cutting_actions, history
from .access import open_to_change
from .forms import ArtCutForm
from .models import Picture


def is_next(thing) -> bool:
    """Whether someone who just added this photo goes on to cut it. One of the back or the signature is fine as it is,
    once the image is there."""
    return thing.collection.type.has.framed and not thing.pictures.filter(cut=Picture.Cut.IMAGE).exists()


def art_cut(request, pk, picture):
    thing = open_to_change(request.user, pk)
    chosen = get_object_or_404(thing.pictures.filter(source_url=""), pk=picture)
    if not thing.collection.type.has.framed or (photo := covers.opened(chosen)) is None:
        raise Http404
    asked = request.method == "POST"
    found = (None, None) if asked else artwork.look(photo)
    image, frame = (
        ArtCutForm(request.POST if asked else None, prefix=name, picture=photo, corners=corners or artwork.WHOLE)
        for name, corners in zip(("image", "frame"), found, strict=True)
    )
    framed, whole = "framed" in request.POST if asked else bool(found[1]), "whole" in request.POST
    if asked and image.is_valid() and (not framed or frame.is_valid()):
        try:
            did = cutting_actions.cut_art(
                request.user, pk, chosen, image, frame if framed else None, whole=whole
            )  # fmt: skip
        except Refused as no:
            image.add_error(None, no.says)
        else:
            history.tell(request, did.says, did.done)
            return redirect("item", pk)
    parts = [
        {"form": image, "prefix": "image", "found": found[0]},
        {"form": frame, "prefix": "frame", "found": found[1]},
    ]
    context = {
        "item": thing, "shelf": thing.collection, "picture": chosen, "parts": parts, "framed": framed, "whole": whole,
        "asked": asked,
    }  # fmt: skip
    return render(request, "art_cut.html", context)
