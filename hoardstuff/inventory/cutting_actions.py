"""What someone can cut out of a photo of a thing: its spine, a card, and for art the image and its frame. The forms
find the part, and this keeps it."""

from django.utils.translation import gettext as _

from hoardstuff.actions import Did, Refused
from hoardstuff.seeing import keeping

from . import card_photos, copies, covers, details, history, spines
from .access import open_to_change
from .forms import CopyPhotoForm
from .models import Action, Picture


def draw_spine(person, pk: int) -> Did:
    """Takes the photo of its spine away, so that it is drawn again."""
    thing = open_to_change(person, pk)
    with history.doing(person, Action.Kind.PICTURE, thing) as done:
        spines.drop(thing)
    return Did(done, _("The spine is drawn again."), thing)


def keep_spine(person, pk: int, part) -> Did:
    """*part* is the spine, cut out and straight."""
    thing = open_to_change(person, pk)
    with history.doing(person, Action.Kind.PICTURE, thing) as done:
        spines.keep(thing, part, own=True)
    return Did(done, _("That's its spine on the shelf now."), thing)


def cut_art(person, pk: int, chosen: Picture, image, frame=None, *, whole: bool = False) -> Did:
    """Puts what was cut out in place of the *chosen* photo, or beside it if that stays *whole*. *image* and *frame*
    are ArtCutForms that fit."""
    thing = open_to_change(person, pk)
    if thing.pictures.count() + (not image.is_whole) + bool(frame) - (not whole) > covers.MOST:
        raise Refused(_("A thing can have up to %(most)s pictures. Remove one first.") % {"most": covers.MOST})
    was_cover = thing.cover in ("", chosen.name)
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
    return Did(done, _("Its pictures are cut out."), thing)


def photo_of_copy(person, pk: int, form: CopyPhotoForm) -> Did:
    """Adds the photo of a card. Out of several that are counted, that one becomes a copy of its own, unless the
    photo is of all of them. Gives the copy that has it. The *form* fits."""
    thing = open_to_change(person, pk)
    several = thing.copies > 1 and not thing.box_id
    if not several and thing.pictures.count() >= covers.MOST:
        raise Refused(_("A thing can have up to %(most)s pictures. Remove one first.") % {"most": covers.MOST})
    given = form.cleaned_data
    try:
        card = card_photos.cut_out(given["picture"], form.corners, card_photos.shape_of(thing))
    except covers.BadPicture as exc:
        raise Refused(_("This part can't be used: %(why)s.") % {"why": exc}) from None
    apart = several and given["which"] != form.ALL
    with history.doing(person, Action.Kind.APART if apart else Action.Kind.PICTURE, thing) as done:
        copy = copies.set_apart(thing, by=person) if apart else thing
        if copy is None:  # someone else took the last one apart just now
            copy = thing
        card_photos.keep(copy, card, by=person, caption=str(dict(form.SIDES)[given["side"]]))
    says = _("Photo added. This copy has a page of its own now.") if copy != thing else _("Photo added.")
    return Did(done, says, copy)
