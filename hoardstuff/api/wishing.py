"""The addresses for wish lists. What others mark as a gift comes only from wishes/gifts.py, which tells the list's
owner nothing, and neither does anything here."""

from functools import partial

from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import Http404

from hoardstuff.inventory.models import CollectionType
from hoardstuff.wishes import actions, gifts, keeping
from hoardstuff.wishes.forms import LinkForm, WishForm, WishListForm
from hoardstuff.wishes.models import Wish, WishList

from . import shapes, telling
from .doors import Asked, door
from .filling import all_there, done, fits, told, typed, unchanged
from .reading import PAGES, paged

wish_door = partial(door, group="Wish lists", of="wish-lists")  # not shown


def _tell(user, lists: list[WishList]) -> list[dict]:
    counted = WishList.objects.filter(pk__in=[one.pk for one in lists]).order_by()
    counts = dict(
        counted.annotate(n=Count("wishes", Q(wishes__got_at=None, wishes__dropped_at=None))).values_list("pk", "n")
    )
    return [telling.wish_list(one, user, counts.get(one.pk, 0)) for one in lists]


@wish_door("GET", "wish-lists", gives=shapes.thing(lists=shapes.many(shapes.WISH_LIST)),
           about="Your wish lists, and those that others share with you.")  # fmt: skip
def wish_lists(request):
    found = WishList.objects.visible_to(request.user).select_related("owner")
    found = found.prefetch_related("memberships__user", "memberships__group")
    return {"lists": _tell(request.user, sorted(found, key=lambda one: (one.name.casefold(), one.pk)))}


@wish_door("GET", "wish-lists/<int:pk>", gives=shapes.WISH_LIST, about="One wish list.")
def one_wish_list(request, pk):
    return _tell(request.user, [actions.open_list(request.user, pk)])[0]


def _tell_wishes(user, found: WishList, wishes) -> list[dict]:
    wishes = list(wishes)
    for one in wishes:
        one.list = found
    gifts.tell(found, user, wishes)
    return [telling.wish(one, marks=gifts.shows_to(found, user)) for one in wishes]


GOT = Asked("got", "What you have by now, instead of what is still on it. Only for your own list.",
            {"type": "string", "enum": ["true", "false"], "default": "false"})  # fmt: skip


@wish_door("GET", "wish-lists/<int:pk>/wishes", gives=shapes.page_of(shapes.WISH), about="What is on a wish list.",
           more="What someone wants most is first, and then what they added last.", asks=(GOT, *PAGES))  # fmt: skip
def wishes(request, pk):
    found, got = actions.open_list(request.user, pk), request.GET.get("got") == "true"
    if got and found.owner_id != request.user.pk:
        raise PermissionDenied
    rows = found.wishes.filter(got_at__isnull=not got).select_related("type").prefetch_related("links")
    return paged(request, rows, partial(_tell_wishes, request.user, found))


@wish_door("GET", "wish-lists/<int:pk>/wishes/<int:wish>/pictures/<str:name>", gives=None,
           about="The picture of a wish, as a JPEG.")  # fmt: skip
def wish_picture(request, pk, wish, name):
    return keeping.cover_of(actions.wish_of(actions.open_list(request.user, pk), wish), name)


# ---- the list


def _list_form(found: WishList, sent: dict) -> WishListForm:
    now = {"name": found.name, "note": found.note, "color": found.wall, "gifts": found.gifts}
    new = {name: value for name, value in sent.items() if name != "was"}
    unchanged(new, sent.get("was", {}), now)
    said = now | new
    return WishListForm(typed(said | {"wall": said["color"]}), instance=found)


def _list_told(request, did) -> dict:
    return {"list": one_wish_list(request, did.thing.pk), **told(did)}


@wish_door("POST", "wish-lists", takes=shapes.NEW_WISH_LIST, gives=shapes.WISH_LIST_DONE, makes=True,
           about="Start a wish list.")  # fmt: skip
def wish_list_add(request, sent):
    return _list_told(request, done(lambda: actions.start(request.user, lambda found: _list_form(found, sent))))


@wish_door("PATCH", "wish-lists/<int:pk>", takes=shapes.WISH_LIST_CHANGES, gives=shapes.WISH_LIST_DONE,
           about="Change a wish list.")  # fmt: skip
def wish_list_change(request, pk, sent):
    return _list_told(request, done(lambda: actions.change(request.user, pk, lambda found: _list_form(found, sent))))


@wish_door("DELETE", "wish-lists/<int:pk>", gives=shapes.DONE, about="Delete a wish list, with all that is on it.",
           more="This can't be undone.")  # fmt: skip
def wish_list_remove(request, pk):
    return told(actions.delete(request.user, pk))


# ---- what is on it


def _form(wish: Wish, kinds, sent: dict, files=None) -> WishForm:
    now = {
        "title": wish.title, "maker": wish.maker, "type": wish.type.slug if wish.type else None, "year": wish.year,
        "identifier": wish.identifier, "copies": wish.count, "note": wish.note, "most_wanted": wish.most_wanted,
    }  # fmt: skip
    new = {name: value for name, value in sent.items() if name not in ("was", "link")}
    unchanged(new, sent.get("was", {}), now)
    said = now | new
    if said["type"]:  # one that isn't there gets a number that no type has
        said["type"] = CollectionType.objects.filter(slug=said["type"]).values_list("pk", flat=True).first() or 0
    form = WishForm(typed(said | {"count": said["copies"]}), files, instance=wish, kinds=kinds)
    all_there(form, [name for name in new if name != "copies"])
    return form


def wish_told(request, did) -> dict:
    found = actions.open_own(request.user, did.thing.list_id)
    return {"wish": _tell_wishes(request.user, found, [actions.wish_of(found, did.thing.pk)])[0], **told(did)}


def _shown(sent: dict) -> keeping.Shown:
    """Asks the shop. Only after whoever wants that was let in."""
    said = fits(LinkForm(typed(sent))).cleaned_data
    return keeping.look_at(said["url"], said["price"])


@wish_door("POST", "wish-lists/<int:pk>/wishes", takes=shapes.NEW_WISH, gives=shapes.WISH_DONE, makes=True,
           asks_first=True, about="Put something on your wish list.")  # fmt: skip
def wish_add(request, pk, sent):
    user = request.user
    actions.open_own(user, pk)
    shown = _shown(sent["link"]) if "link" in sent else None

    def work():
        did = done(lambda: actions.add(user, pk, lambda wish, kinds: _form(wish, kinds, sent), shown=shown))
        return wish_told(request, did)

    return work


@wish_door("POST", "wish-lists/<int:pk>/wishes/from-shop", takes=shapes.NEW_LINK, gives=shapes.WISH_DONE, makes=True,
           asks_first=True, about="Put what a shop's page sells on your wish list.",
           more="Not every shop tells other programs what it sells. Then the code is `refused`.")  # fmt: skip
def wish_from_shop(request, pk, sent):
    actions.open_own(request.user, pk)
    shown = _shown(sent)
    return lambda: wish_told(request, actions.add_from_shop(request.user, pk, shown))


@wish_door("PATCH", "wish-lists/<int:pk>/wishes/<int:wish>", takes=shapes.WISH_CHANGES, gives=shapes.WISH_DONE,
           about="Change what you said of a wish.")  # fmt: skip
def wish_change(request, pk, wish, sent):
    def fill(thing, kinds) -> WishForm:
        return _form(thing, kinds, sent)

    return wish_told(request, done(lambda: actions.edit(request.user, pk, wish, fill)))


@wish_door("DELETE", "wish-lists/<int:pk>/wishes/<int:wish>", gives=shapes.DONE, about="Take a wish off your list.",
           more="For something that you have by now, use `/got`.")  # fmt: skip
def wish_remove(request, pk, wish):
    return told(actions.remove(request.user, pk, wish))


@wish_door("POST", "wish-lists/<int:pk>/wishes/<int:wish>/picture", takes=shapes.WISH_PICTURE, as_form=True,
           gives=shapes.WISH_DONE, about="Give a wish a picture, in place of the one it has.")  # fmt: skip
def wish_picture_add(request, pk, wish, sent):
    def fill(thing, kinds) -> WishForm:
        return _form(thing, kinds, {}, {"cover_file": request.FILES.get("picture")})

    return wish_told(request, done(lambda: actions.edit(request.user, pk, wish, fill)))


@wish_door("DELETE", "wish-lists/<int:pk>/wishes/<int:wish>/picture", gives=shapes.WISH_DONE,
           about="Take the picture of a wish away.")  # fmt: skip
def wish_picture_remove(request, pk, wish):
    def fill(thing, kinds) -> WishForm:
        return _form(thing, kinds, {})

    return wish_told(request, done(lambda: actions.edit(request.user, pk, wish, fill, clear=True)))


@wish_door("POST", "wish-lists/<int:pk>/wishes/<int:wish>/got",
           takes=shapes.thing(collection=shapes.maybe(shapes.NUMBER, "One of the same type, where you can add things, "
                                                      "or null for none.")),
           gives=shapes.WISH_GOT, about="Say that you have it now, and put it in a collection.")  # fmt: skip
def wish_got(request, pk, wish, sent):
    did = actions.got(request.user, pk, wish, sent["collection"])
    return {"item": did.beside and did.beside.pk, **told(did)}


@wish_door("DELETE", "wish-lists/<int:pk>/wishes/<int:wish>/got", gives=shapes.WISH_DONE,
           about="Put a wish back on the list after all.",
           more="What it became in a collection stays there.")  # fmt: skip
def wish_not_got(request, pk, wish):
    return wish_told(request, actions.not_got(request.user, pk, wish))


# ---- where to buy it


@wish_door("POST", "wish-lists/<int:pk>/wishes/<int:wish>/links", takes=shapes.NEW_LINK, gives=shapes.WISH_DONE,
           makes=True, asks_first=True, about="Say where it can be bought.")  # fmt: skip
def wish_link_add(request, pk, wish, sent):
    actions.wish_of(actions.open_own(request.user, pk), wish)
    shown = _shown(sent)
    return lambda: wish_told(request, actions.add_link(request.user, pk, wish, shown))


@wish_door("DELETE", "wish-lists/<int:pk>/wishes/<int:wish>/links/<int:link>", gives=shapes.WISH_DONE,
           about="Take a link to a shop away.")  # fmt: skip
def wish_link_remove(request, pk, wish, link):
    return wish_told(request, actions.remove_link(request.user, pk, wish, link))


# ---- giving


@wish_door("POST", "wish-lists/<int:pk>/wishes/<int:wish>/gift", gives=shapes.DONE,
           about="Mark that you will give it. The list's owner doesn't see that.",
           more="Once for each, when they would like several. Not in your own list, or one without "
           "`gifts`.")  # fmt: skip
def gift_add(request, pk, wish):
    found = actions.open_list(request.user, pk)
    return told(gifts.give(found, actions.wish_of(found, wish), request.user))


@wish_door("DELETE", "wish-lists/<int:pk>/wishes/<int:wish>/gift", gives=shapes.DONE,
           about="Take back that you will give it.")  # fmt: skip
def gift_remove(request, pk, wish):
    found = actions.open_list(request.user, pk)
    if (did := gifts.take_back(found, actions.wish_of(found, wish), request.user)) is None:
        raise Http404
    return told(did)
