"""Cutting art out of a photo of it: only the image, and the image with its frame. Both are ordinary pictures of the
thing. Where the edges seem to be, artwork.py finds, and the page lets people put it right."""

from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _

from hoardstuff.seeing import keeping

from . import artwork, covers, details, history
from .access import open_to_change
from .forms import ArtCutForm
from .models import Action, Picture


def is_next(thing) -> bool:
    """Whether someone who just added this photo goes on to cut it. One of the back or the signature is fine as it is,
    once the image is there."""
    return artwork.is_art(thing.collection.type) and not thing.pictures.filter(cut=Picture.Cut.IMAGE).exists()


def art_cut(request, pk, picture):
    thing = open_to_change(request.user, pk)
    chosen = get_object_or_404(thing.pictures.filter(source_url=""), pk=picture)
    if not artwork.is_art(thing.collection.type) or (photo := covers.opened(chosen)) is None:
        raise Http404
    asked = request.method == "POST"
    found = (None, None) if asked else artwork.look(photo)
    image, frame = (
        ArtCutForm(request.POST if asked else None, prefix=name, picture=photo, corners=corners or artwork.WHOLE)
        for name, corners in zip(("image", "frame"), found, strict=True)
    )
    framed, whole = "framed" in request.POST if asked else bool(found[1]), "whole" in request.POST
    if asked and image.is_valid() and (not framed or frame.is_valid()):
        if thing.pictures.count() + (not image.is_whole) + framed - (not whole) > covers.MOST:
            image.add_error(
                None, _("A thing can have up to %(most)s pictures. Remove one first.") % {"most": covers.MOST}
            )
        else:
            _keep(request, thing, chosen, image, frame if framed else None, whole=whole)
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


def _keep(request, thing, chosen, image, frame, *, whole: bool) -> None:
    """Puts what was cut out in place of the photo, or beside it."""
    person, was_cover = request.user, thing.cover in ("", chosen.name)
    with history.doing(person, Action.Kind.PICTURE, thing) as done, details.changing(thing, by=person):

        def add(part, caption, cut):
            made = covers.add(thing, part, by=person, caption=caption, cut=cut)
            history.note(thing, "picture", None, made.name)
            return made

        alone = chosen if image.is_whole else add(image.part, chosen.caption, Picture.Cut.IMAGE)
        if frame:
            add(frame.part, _("With its frame"), Picture.Cut.AROUND)
        if was_cover:
            covers.choose(thing, alone)
        if image.is_whole or whole:
            chosen.cut = Picture.Cut.IMAGE if image.is_whole else Picture.Cut.AROUND
            chosen.save(update_fields=["cut"])
        else:
            covers.drop(thing, chosen)
        keeping.settle([thing.pk])
    history.tell(request, _("Its pictures are cut out."), done)
