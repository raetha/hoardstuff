"""The addresses for what is on a thing or goes with it: files, the codes of stickers and labels, and what was made for
it, such as an expansion for a game."""

from django.http import Http404
from django.utils.translation import gettext as _

from hoardstuff.files import actions as filing
from hoardstuff.files.views import answer
from hoardstuff.inventory import access, addition_actions, tag_actions, tags
from hoardstuff.inventory.places import Places

from . import shapes
from .changing import place_told, with_item
from .doors import Asked, Wrong, door

CODE = (Asked("code", "What the sticker or label says."),)


# ---- files


@door("GET", "items/<int:pk>/files/<int:file>", gives="application/octet-stream", group="Things",
      about="What is in a file of a thing.",
      more="Its own type is in `Content-Type`, and is one of PDF, pictures, and Office and text files.")  # fmt: skip
def file_content(request, pk, file):
    return answer(request.user, access.open_item(request.user, pk), file)


@door("POST", "items/<int:pk>/files", takes=shapes.FILE_SENT, as_form=True, gives=shapes.FILE_DONE, makes=True,
      group="Things", about="Give a thing a file, such as its receipt.")  # fmt: skip
def file_add(request, pk, sent):
    upload = request.FILES.get("file")
    if upload is None:
        raise Wrong(422, "wrong_shape", _("Some of this can't be used."), fields={"file": [_("Send a file.")]})
    what, kinds = sent.get("what", "other"), shapes.FILE_KINDS["enum"]
    if what not in kinds:
        says = _("This has to be one of: %(words)s.") % {"words": ", ".join(kinds)}
        raise Wrong(422, "wrong_shape", _("Some of this can't be used."), fields={"what": [says]})
    did = filing.add(request.user, pk, upload, what=what, shared=sent.get("shared") == "true")
    return with_item(request, did, file=did.beside.pk)


@door("PATCH", "items/<int:pk>/files/<int:file>", takes=shapes.FILE_CHANGE, gives=shapes.ITEM_DONE, group="Things",
      about="Say who sees a file.")  # fmt: skip
def file_change(request, pk, file, sent):
    return with_item(request, filing.share(request.user, pk, file, sent["shared"]))


@door("DELETE", "items/<int:pk>/files/<int:file>", gives=shapes.ITEM_DONE, group="Things",
      about="Take a file away from a thing.")  # fmt: skip
def file_remove(request, pk, file):
    return with_item(request, filing.remove(request.user, pk, file))


# ---- codes


@door("GET", "tags", gives=shapes.TAGGED, group="Things", about="What a sticker, label or NFC tag is on.",
      more="Takes the address on a label from HoardStuff too. Your own things and places come first: others' are only "
      "there when you have none with that code. For the barcode of a product, search with `/items?q=`.",
      asks=CODE)  # fmt: skip
def tagged(request):
    code = tags.read(request.GET.get("code", ""))
    places, things = tags.holders(request.user, code, access.shelves_of(request.user), Places(request.user))
    return {"code": code, "items": [one.pk for one in things], "places": [one.pk for one in places]}


def _put_on(user, holder, sent: dict):
    one = sent.get("one", False)
    if "code" not in sent:
        return tag_actions.make(user, holder, one=one)
    try:
        return tag_actions.put_on(user, holder, sent["code"], one=one, instead=sent.get("instead", False))
    except tag_actions.Taken as no:
        if no.by is None:
            raise
        raise Wrong(422, "taken", no.says) from None


def _take_off(request, holder):
    """Written as it is on the sticker, since "aB1" and "ab1" can be two."""
    code = tags.read(request.GET.get("code", ""))
    tag = next((tag for tag in holder.tags.all() if tag.code == code), None)
    if tag is None:
        raise Http404
    return tag_actions.take_off(request.user, holder, tag.pk)


TAKEN = (
    "When something else has the code, the answer is 422. With the code `taken`, you can send it "  # not shown
    "again with `instead`."
)


@door("POST", "items/<int:pk>/tags", takes=shapes.NEW_TAG, gives=shapes.TAG_DONE, makes=True, group="Things",
      about="Put a code on a thing, or have one made for a label.", more=TAKEN)  # fmt: skip
def tag_add(request, pk, sent):
    did = _put_on(request.user, tag_actions.open_holder(request.user, item=pk), sent)
    return with_item(request, did, code=did.beside)


@door("DELETE", "items/<int:pk>/tags", gives=shapes.ITEM_DONE, group="Things", about="Take a code off a thing.",
      asks=CODE)  # fmt: skip
def tag_remove(request, pk):
    return with_item(request, _take_off(request, tag_actions.open_holder(request.user, item=pk)))


@door("POST", "places/<int:pk>/tags", takes=shapes.PLACE_TAG, gives=shapes.PLACE_DONE, makes=True, group="Places",
      about="Put a code on a place, such as the sticker on a box.", more=TAKEN)  # fmt: skip
def place_tag_add(request, pk, sent):
    return place_told(request, _put_on(request.user, tag_actions.open_holder(request.user, place=pk), sent))


@door("DELETE", "places/<int:pk>/tags", gives=shapes.PLACE_DONE, group="Places", about="Take a code off a place.",
      more="The `code` of its own label always stays.", asks=CODE)  # fmt: skip
def place_tag_remove(request, pk):
    return place_told(request, _take_off(request, tag_actions.open_holder(request.user, place=pk)))


# ---- what goes with it


@door("POST", "items/<int:pk>/goes-with", takes=shapes.NUMBERS, gives=shapes.ITEM_DONE, group="Things",
      about="Say what a thing goes with, such as the games that an expansion is for.",
      more="Only for types where things can go with others. What isn't of the same type is left out.")  # fmt: skip
def goes_with(request, pk, sent):
    return with_item(request, addition_actions.put_together(request.user, pk, sent["items"], base=False))


@door("DELETE", "items/<int:pk>/goes-with/<int:other>", gives=shapes.ITEM_DONE, group="Things",
      about="Say that a thing doesn't go with another one.")  # fmt: skip
def goes_without(request, pk, other):
    return with_item(request, addition_actions.take_apart(request.user, pk, other, base=False))
