"""The addresses for lists and favorites. What someone may see of a list is said in lists/showing.py."""

from functools import partial

from django.http import Http404
from django.utils.translation import gettext as _

from hoardstuff.inventory.picture_views import cover_of
from hoardstuff.lists import actions
from hoardstuff.lists.forms import ListForm
from hoardstuff.lists.models import ThingList
from hoardstuff.lists.showing import Showing, all_of

from . import shapes, telling
from .doors import Wrong, door
from .filling import all_there, done, told, typed, unchanged
from .reading import MOST, PAGES, paged

list_door = partial(door, group="Lists", of="lists")


def _tell(user, lists: list[ThingList]) -> list[dict]:
    adding = set(ThingList.objects.open_to(user).values_list("pk", flat=True))
    _showing, rows = all_of(user, lists)
    return [telling.thing_list(one, user, len(rows[one.pk]), adds=one.pk in adding) for one in lists]


@list_door("GET", "lists", gives=shapes.thing(lists=shapes.many(shapes.LIST)),
           about="Your lists, and those that others share with you.")  # fmt: skip
def lists(request):
    found = ThingList.objects.visible_to(request.user).select_related("owner")
    found = found.prefetch_related("memberships__user", "memberships__group")
    return {
        "lists": _tell(request.user, sorted(found, key=lambda one: (not one.favorites, one.name.casefold(), one.pk)))
    }


@list_door("GET", "lists/<int:pk>", gives=shapes.LIST, about="One list.")
def one_list(request, pk):
    return _tell(request.user, [actions.open_list(request.user, pk)])[0]


@list_door("GET", "lists/<int:pk>/items", gives=shapes.page_of(shapes.LISTED), about="What is in a list, by title.",
           more="You see a thing when you can open its collection, or when whoever added it may show it to "
           "anyone.", asks=PAGES)  # fmt: skip
def list_items(request, pk):
    showing = Showing(actions.open_list(request.user, pk), request.user)

    def tell(some) -> list[dict]:
        some = list(some)
        showing.ready(*some)
        showing.tell_adders(*some)
        return [telling.listed(one, pk) for one in some]

    return paged(request, showing.items.order_by("sort_title", "pk"), tell)


@list_door("GET", "lists/<int:pk>/items/<int:item>/pictures/<str:name>", gives=None,
           about="The cover of a thing in a list, as a JPEG.")  # fmt: skip
def list_picture(request, pk, item, name):
    thing = Showing(actions.open_list(request.user, pk), request.user).get(item)
    if thing is None:
        raise Http404
    return cover_of(thing, name)


def _form(found: ThingList, sent: dict) -> ListForm:
    now = {"name": found.name, "note": found.note, "color": found.wall}
    new = {name: value for name, value in sent.items() if name != "was"}
    unchanged(new, sent.get("was", {}), now)
    said = now | new
    form = ListForm(typed({"name": said["name"], "note": said["note"], "wall": said["color"]}), instance=found)
    all_there(form, [name for name in new if name != "color"])
    return form


def _told(request, did) -> dict:
    return {"list": one_list(request, did.thing.pk), "says": did.says}


@list_door("POST", "lists", takes=shapes.NEW_LIST, gives=shapes.LIST_DONE, makes=True, about="Start a list.")
def list_add(request, sent):
    return _told(request, done(lambda: actions.start(request.user, lambda found: _form(found, sent))))


@list_door("PATCH", "lists/<int:pk>", takes=shapes.LIST_CHANGES, gives=shapes.LIST_DONE,
           about="Change what a list is called, or what it says.")  # fmt: skip
def list_change(request, pk, sent):
    return _told(request, done(lambda: actions.change(request.user, pk, lambda found: _form(found, sent))))


@list_door("DELETE", "lists/<int:pk>", gives=shapes.SAYS, about="Delete a list.",
           more="The things that were in it stay in their collections. This can't be undone.")  # fmt: skip
def list_remove(request, pk):
    return {"says": actions.delete(request.user, pk).says}


@list_door("POST", "lists/<int:pk>/items", takes=shapes.NUMBERS, gives=shapes.DONE, about="Put things in a list.",
           more="What is in it already stays. In someone else's list this needs the role `add`.")  # fmt: skip
def list_put(request, pk, sent):
    if len(sent["items"]) > MOST:
        says = _("Send up to %(most)s at a time.") % {"most": MOST}
        raise Wrong(422, "too_many", says, fields={"items": [says]})
    return told(actions.add_numbers(request.user, pk, list(dict.fromkeys(sent["items"]))))


@list_door("DELETE", "lists/<int:pk>/items/<int:item>", gives=shapes.DONE, about="Take a thing out of a list.",
           more="In someone else's list, only what you put in.")  # fmt: skip
def list_take_out(request, pk, item):
    return told(actions.take_out(request.user, pk, item))


@list_door("PUT", "items/<int:pk>/favorite", gives=shapes.DONE, about="Put a thing in your favorites.",
           more="They are a list, with `favorites` true.")  # fmt: skip
def favorite_add(request, pk):
    return told(actions.favorite(request.user, pk, True))


@list_door("DELETE", "items/<int:pk>/favorite", gives=shapes.DONE, about="Take a thing out of your favorites.")
def favorite_remove(request, pk):
    return told(actions.favorite(request.user, pk, False))
