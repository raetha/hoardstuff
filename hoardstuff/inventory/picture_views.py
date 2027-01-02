"""The files of pictures, for whoever may see them."""

import re

from django.contrib.auth.decorators import login_not_required
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404

from hoardstuff import public_links

from . import covers
from .access import open_public_item
from .models import Item


def item_cover(request, pk, name):
    from .removing import open_removed

    # A page asks for a hundred of these at once, so nothing is fetched that only other pages need.
    thing = Item.objects.select_related("collection").filter(pk=pk, collection__binned_at=None).first()
    if thing is None:
        thing = open_removed(request.user, pk)
    elif not thing.collection.is_seen_by(request.user):
        raise Http404
    return cover_of(thing, name)


@login_not_required
def public_cover(request, token, pk, name):
    return public_links.unlisted(cover_of(open_public_item(token, pk), name))


def cover_of(thing, name):
    """The picture of a thing with this file name, for someone who may open the thing."""
    parts = re.fullmatch(r"(\w{1,40})(-[sm])?\.jpg", name)
    if not parts:
        raise Http404
    whole, size = f"{parts[1]}.jpg", parts[2] or ""
    if whole == thing.spine and not size:
        return send(whole)
    # Someone's other pictures of a thing may show more than its cover, so the public link leaves them out.
    if whole != thing.cover and (thing.collection.public or not thing.pictures.filter(name=whole).exists()):
        raise Http404
    return send(whole, size)


def send(whole: str, size: str = ""):
    """The file of a picture that whoever asks may see."""
    try:
        picture = default_storage.open(covers.path(whole, size))
    except FileNotFoundError as exc:
        raise Http404 from exc
    # A new picture gets a new name, so a browser can keep this one.
    return FileResponse(
        picture, content_type="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"}
    )
