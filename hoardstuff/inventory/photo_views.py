"""A photo of someone's own copy of a card, cut out along its edges.

It is an ordinary Picture without a source_url (copies.own_photos). The photo is only kept once it is cut out: what
lay around the card is nobody's business. Where the card is, the page finds (static/card-photo.js), and without
JavaScript this does."""

import logging

from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _

from . import copies, covers, cropping, details, history, looks, spines
from .access import open_to_change
from .forms import CopyPhotoForm
from .models import Action

log = logging.getLogger(__name__)
SHAPE = 63 / 88  # of a card, its width for its height
NEARLY = 0.12  # how far a guess may be off that


def copy_photo(request, pk):
    """Adds a photo of one copy. Out of several that are counted, that one becomes a copy of its own."""
    thing = open_to_change(request.user, pk)
    if not copies.are_cards(thing.collection.type):
        raise Http404
    several = thing.copies > 1 and not thing.box_id
    full = not several and thing.pictures.count() >= covers.MOST
    form = CopyPhotoForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and not full and form.is_valid():
        try:
            card = cut_out(form.cleaned_data["picture"], form.corners, shape_of(thing))
        except covers.BadPicture as exc:
            form.add_error("picture", _("This part can't be used: %(why)s.") % {"why": exc})
        else:
            side = dict(CopyPhotoForm.SIDES)[form.cleaned_data["side"]]
            apart = several and form.cleaned_data["which"] != form.ALL
            with history.doing(request.user, Action.Kind.APART if apart else Action.Kind.PICTURE, thing) as done:
                copy = copies.set_apart(thing, by=request.user) if apart else thing
                if copy is None:  # someone else took the last one apart just now
                    copy = thing
                keep(copy, card, by=request.user, caption=str(side))
            said = _("Photo added. This copy has a page of its own now.") if copy != thing else _("Photo added.")
            history.tell(request, said, done)
            return redirect("item", copy.pk)
    context = {
        "item": thing, "shelf": thing.collection, "wall_style": looks.wall_style(thing.collection.wall), "form": form,
        "several": several, "full": full, "most": covers.MOST,
        "published": _published(thing),
    }  # fmt: skip
    return render(request, "copy_photo.html", context)


def _published(thing):
    """The picture that a source has of this card. The page lines the photo up with it."""
    return next((picture for picture in reversed(thing.pictures.all()) if picture.source_url), None)


def shape_of(thing) -> float:
    """How wide this card is for its height. Not all games have cards of one size."""
    picture = _published(thing)
    if not picture:
        return SHAPE
    shape = min(picture.width, picture.height) / max(picture.width, picture.height)
    return shape if abs(shape - SHAPE) < NEARLY else SHAPE


def cut_out(photo, corners, shape: float):
    """Only the card. Without *corners*, where it seems to be, or the whole photo when that can't be told."""
    if not corners:
        for guess in spines.guesses(photo):
            places = cropping.in_pixels(photo, guess)
            size = cropping.size_between(places) if places else (0, 1)
            if abs(min(size) / max(size) - shape) < NEARLY and min(size) >= 60:
                corners = guess
                break
    return cropping.flat(photo, corners, shape=shape) if corners else photo


def scanned(request, shelf):
    """The photo that came along with a card someone scanned, which their phone has cut out already. A card without its
    photo is still worth adding, so one that can't be read is left out."""
    given = request.FILES.get("photo")
    if not given or given.size > covers.MAX_BYTES or not copies.are_cards(shelf.type):
        return None
    try:
        return covers.read(given.read(), least=60)
    except covers.BadPicture as exc:
        log.info("the photo of a scanned card was left out: %s", exc)
        return None


@transaction.atomic
def keep(thing, card, *, by, caption: str) -> None:
    """Adds a photo of this copy. It is only the cover while there is nothing better to show, now or soon."""
    picture = covers.add(thing, card, by=by, caption=caption)
    history.note(thing, "picture", None, picture.name)
    if not thing.cover and not thing.source_id:
        with details.changing(thing, by=by):
            covers.choose(thing, picture)
