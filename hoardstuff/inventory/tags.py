"""Tags: codes that people put on their things and places, and what a scan finds with them.

A barcode says what a thing is. A tag says which one it is: a sticker with a number, a label printed here, or an NFC
tag. The code is all that is kept, and it gives nobody access: whoever scans one only finds what they could open
anyway, and hears nothing about the rest.

Codes aren't unique on a server, since two homes can both have stickers from 0001. Someone's own things and places
come first, and only those keep a code from being used again."""

import re
import time

from django.contrib import messages
from django.db.models import Q
from django.urls import reverse
from django.utils.translation import gettext as _

from . import history, identifiers, private
from .access import shelve, shelves_of
from .models import Item, Place, Tag, new_code
from .places import Places

MOST = 20  # on one thing
OURS = re.compile(f"[{Place.LETTERS}]{{{Place.CODE}}}")  # what a label from here says
MOST_FOUND = 200  # with one barcode
WAITS = 15 * 60  # seconds that a code waits for the next thing someone adds


class BadTag(ValueError):
    """Says why a code can't be put on something."""


class Taken(BadTag):
    """It is on something else already, which is *by*."""

    def __init__(self, by):
        self.by = by
        super().__init__(_("That code is on %(called)s already.") % {"called": called(by)})


def called(holder) -> str:
    return holder.path if isinstance(holder, Place) else holder.called


def code_in(text: str) -> str:
    """The code on a label from here. Whatever server it names, it is only looked for on this one."""
    found = re.search(rf"/at/({OURS.pattern})/?$", text.strip(), re.IGNORECASE)
    return found[1].upper() if found else ""


def read(text: str) -> str:
    """The code in what was scanned or typed. Of a label from here only its code counts, whatever server it names."""
    text = "".join(letter for letter in text if letter.isprintable()).strip()
    return code_in(text) or text


def key_of(code: str) -> str:
    """What a code is looked for by: the same for every way of reading a barcode, and for small and large letters."""
    return (identifiers.parse(code) or code).casefold()[: Tag.LONGEST]


def looks_like_one(text: str) -> bool:
    """Whether something typed is more likely a code than a title."""
    return " " not in text and any(letter.isdecimal() for letter in text)


def holders(user, code: str, shelves: dict, places: Places) -> tuple[list, list]:
    """The places and the things with this code that someone sees: *places*, *things*. Their own come first: others'
    only count when they have none."""
    if not code:
        return [], []
    rows = list(Tag.objects.filter(key=key_of(code)))
    here = {row.place_id: (row.code == code, places.get(row.place_id)) for row in rows if row.place_id}
    if label := places.labelled(code):
        here[label.pk] = (True, label)
    exact = {row.item_id: row.code == code for row in rows if row.item_id}
    things = Item.objects.filter(pk__in=list(exact), collection__in=list(shelves)).select_related("owner", "box")
    things = shelve(things.order_by("sort_title", "pk"), shelves)
    found = [(sure, place) for sure, place in here.values() if place] + [(exact[item.pk], item) for item in things]
    mine = [(sure, one) for sure, one in found if isinstance(one, Place) or private.knows(one, user)]
    found = mine or found
    if any(sure for sure, _one in found):  # "aB1" and "ab1" can be two stickers
        found = [(sure, one) for sure, one in found if sure]
    found = [one for _sure, one in found]
    return [one for one in found if isinstance(one, Place)], [one for one in found if isinstance(one, Item)]


def page_of(user, code: str) -> str:
    """The page of the only place or thing with this code, if there is one."""
    here, things = holders(user, code, shelves_of(user), Places(user))
    if len(here) + len(things) != 1:
        return ""
    return reverse("place", args=[here[0].pk]) if here else things[0].href


# ---- putting them on


def put_on(user, holder, code: str, *, instead: bool = False) -> str:
    """Puts a code on a thing or a place that this person may change, and returns it. *instead* takes it off what it
    is on now, if they may change that too."""
    code = read(code)
    if not code:
        raise BadTag(_("Scan or type a code."))
    if len(code) > Tag.LONGEST:
        raise BadTag(_("That code is too long. Up to %(longest)s letters fit.") % {"longest": Tag.LONGEST})
    shelves = shelves_of(user)
    number = identifiers.parse(code)
    if number and Item.objects.filter(identifier=number, collection__in=list(shelves)).exists():
        raise BadTag(
            _("That is the barcode of a product, which every copy has. Use a sticker with a number of its own.")
        )
    here, things = holders(user, code, shelves, Places(user))
    things = [thing for thing in things if private.knows(thing, user)]
    if holder in here or holder in things:
        return code
    for other in [*here, *things]:
        if not instead or not can_take_off(user, other, code):
            raise Taken(other)
    history.watch_rows("tags", *(one for one in {holder, *things} if isinstance(one, Item)))
    if holder.tags.count() >= MOST:
        raise BadTag(_("Up to %(most)s codes fit on one thing. Take one off first.") % {"most": MOST})
    history.watch_places(*here)
    for other in [*here, *things]:
        other.tags.filter(key=key_of(code)).delete()
    holder.tags.create(code=code)
    return code


def can_take_off(user, holder, code: str) -> bool:
    """Whoever sees a place may change it. The code of its own label stays with it."""
    if isinstance(holder, Place):
        return holder.code != code
    return holder.can_change(user)


def label_of(item: Item) -> str:
    """The code on a thing's printed label. It gets one when it has none."""
    codes = [tag.code for tag in item.tags.all()]
    if known := next(filter(OURS.fullmatch, codes), None):
        return known
    history.watch_rows("tags", item)
    return item.tags.create(code=new_code()).code


def with_labels(user, wanted: list[int]) -> list[Item]:
    """The things among these that have a code from here, for who may know it. In the order they are asked for."""
    shelves = shelves_of(user)
    found = Item.objects.filter(pk__in=wanted, collection__in=list(shelves)).select_related("owner")
    known = {}
    for item in shelve(found.prefetch_related("tags"), shelves):
        if private.knows(item, user) and any(OURS.fullmatch(tag.code) for tag in item.tags.all()):
            known[item.pk] = item
    return [known[pk] for pk in dict.fromkeys(wanted) if pk in known]


# ---- a code that waits for the next thing someone adds


def wait(request, code: str) -> None:
    if code := read(code)[: Tag.LONGEST]:
        request.session["adding-tag"] = [code, int(time.time())]
    else:
        request.session.pop("adding-tag", None)


def waiting(request) -> str:
    code, since = request.session.get("adding-tag") or ("", 0)
    return code if time.time() - since < WAITS else ""


def take_waiting(request, item: Item) -> None:
    """Puts it on what was added now."""
    if code := waiting(request):
        try:
            put_on(request.user, item, code)
        except BadTag as exc:
            messages.error(request, str(exc))
    request.session.pop("adding-tag", None)


# ---- what a scan finds


def with_barcode(asked: str, shelves: dict) -> tuple[list[Item], bool]:
    """The things with a product's barcode, and whether that only says which comic it is, not which issue."""
    code = identifiers.parse(asked)
    things = Item.objects.filter(collection__in=list(shelves)).select_related("owner", "box")
    things = things.order_by("sort_title", "pk")
    found, issues = list(things.filter(identifier=code or asked)[:MOST_FOUND]), False
    issues_here = any(shelf.type.has.issues for shelf in shelves.values())
    if not found and issues_here and code and len(code) in (12, 13) and not identifiers.is_isbn(code):
        # Without the small barcode it says which comic it is, but not which issue.
        found = list(things.filter(Q(identifier__regex=rf"^{code}([0-9]{{2}}|[0-9]{{5}})$"))[:MOST_FOUND])
        issues = bool(found)
    return shelve(found, shelves), issues


def things_tagged(code: str) -> list[int]:
    """The numbers of all things with this code, whoever's they are. For a search that looks at who asks itself."""
    code = read(code)
    return list(Tag.objects.filter(key=key_of(code)).exclude(item=None).values_list("item_id", flat=True))
