"""A photo of someone's own copy of a card, cut out along its edges.

It is an ordinary Picture without a source_url (copies.own_photos). The photo is only kept once it is cut out: what
lay around the card is nobody's business. Where the card is, the page finds (static/card-photo.js), and without
JavaScript this does."""

from django.db import transaction

from . import covers, cropping, details, history, spines

SHAPE = 63 / 88  # of a card, its width for its height
NEARLY = 0.12  # how far a guess may be off that


def published(thing):
    """The picture that a source has of this card. The page lines the photo up with it."""
    return next((picture for picture in reversed(thing.pictures.all()) if picture.source_url), None)


def shape_of(thing) -> float:
    """How wide this card is for its height. Not all games have cards of one size."""
    picture = published(thing)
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


@transaction.atomic
def keep(thing, card, *, by, caption: str) -> None:
    """Adds a photo of this copy. It is only the cover while there is nothing better to show, now or soon."""
    picture = covers.add(thing, card, by=by, caption=caption)
    history.note(thing, "picture", None, picture.name)
    if not thing.cover and not thing.source_id:
        with details.changing(thing, by=by):
            covers.choose(thing, picture)
