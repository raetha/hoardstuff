"""The addresses that only look. Each gets its collections and things from inventory/access.py, as the pages do."""

import uuid
from collections import Counter
from decimal import Decimal

from django.db.models import prefetch_related_objects
from django.http import Http404
from django.utils import translation
from django.utils.translation import gettext as _

from hoardstuff import BUILD, asked, extras, packages, siteconfig
from hoardstuff.inventory import access
from hoardstuff.inventory import things as all_things
from hoardstuff.inventory.finding import SORTS, Found, in_order
from hoardstuff.inventory.models import CollectionType, Item
from hoardstuff.inventory.picture_views import cover_of
from hoardstuff.inventory.places import Places
from hoardstuff.lending import loans
from hoardstuff.plugins import parts
from hoardstuff.siteconfig.models import Setting

from . import shapes, telling
from .doors import Asked, Wrong, door

USUAL, MOST = 50, 200  # things on one page
NUMBER = {"type": "integer", "minimum": 1}


# ---- the server


def _server_id() -> str:
    """Made when the first program asks. Two that ask at once get the same one."""
    if known := siteconfig.get("server_id"):
        return known
    return Setting.objects.get_or_create(key="server_id", defaults={"value": str(uuid.uuid4())})[0].value


@door("GET", "", gives=shapes.ABOUT, group="Server", about="What server this is, and who you are there.",
      more="Ask this first. It says whether the token works, what it may do and which parts there are.")  # fmt: skip
def about(request):
    return {
        "name": siteconfig.get("site_name"),
        "server": _server_id(),
        "version": BUILD,
        "you": telling.person(request.user),
        "may_change": request.token.changes,
        "language": translation.get_language(),
        "currency": siteconfig.get("currency"),
        "features": [key for key in extras.every() if extras.is_on(key)] + sorted(packages.PLUGINS),
    }


def _sums(things) -> dict:
    known = (thing.worth for thing in things if thing.worth is not None)
    return {
        "things": len(things), "copies": sum(thing.copies for thing in things),
        "worth": float(sum(known, Decimal(0))),
    }  # fmt: skip


@door("GET", "summary", gives=shapes.SUMMARY, group="Server", about="Everything you can see, in a few numbers.",
      more="Made for dashboards such as Home Assistant. Asking every few minutes is fine.")  # fmt: skip
def summary(request):
    seen = all_things.seen_by(request.user)
    by_shelf = {pk: [] for pk in seen.shelves}
    for thing in seen.things:
        by_shelf[thing.collection_id].append(thing)
    found = {"currency": siteconfig.get("currency"), **_sums(seen.things)} | {
        "collections": [
            {"id": shelf.pk, "name": shelf.name, "type": shelf.type.slug, **_sums(by_shelf[shelf.pk])}
            for shelf in seen.shelves.values()
        ]
    }
    if extras.is_on("loans"):
        lent = loans.lent_by(request.user, seen.shelves)
        found["loans"] = {
            "lent": len(lent), "late": sum(1 for loan in lent if loan.late),
            "borrowed": len(loans.borrowed_by(request.user, seen.shelves)),
        }  # fmt: skip
    return found | {"plugins": parts.home_data(request)}


# ---- types and collections


@door("GET", "types", gives=shapes.thing(types=shapes.many(shapes.TYPE)), group="Types",
      about="Every type of collection on this server, and the fields of each.")  # fmt: skip
def types(request):
    return {"types": [telling.kind(one) for one in CollectionType.objects.all()]}


@door("GET", "types/<slug:key>", gives=shapes.TYPE, group="Types", about="One type.")
def one_type(request, key):
    found = CollectionType.objects.filter(slug=key).first()
    if found is None:
        raise Http404
    return telling.kind(found)


@door("GET", "collections", gives=shapes.thing(collections=shapes.many(shapes.COLLECTION)), group="Collections",
      about="The collections you can see: your own, and what others share with you.")  # fmt: skip
def collections(request):
    seen = all_things.seen_by(request.user)
    counts = Counter(thing.collection_id for thing in seen.things)
    return {"collections": [telling.collection(one, counts[one.pk]) for one in seen.shelves.values()]}


@door("GET", "collections/<int:pk>", gives=shapes.COLLECTION, group="Collections",
      about="One collection, with the fields that its things can have.")  # fmt: skip
def one_collection(request, pk):
    shelf = access.open_collection(request.user, pk)
    return telling.collection(shelf, shelf.items.count(), whole=True)


@door("GET", "collections/<int:pk>/versions", gives=shapes.VERSIONS, group="Collections",
      about="The version of everything in a collection, for a program that keeps a copy.",
      more="Compare these with the versions you have. Fetch what is new or different with `/items?ids=`, and drop what "
      "isn't in here: it was removed, moved to another collection, or isn't shared with you any more. Send the `ETag` "
      "back as `If-None-Match`, and the answer is an empty 304 while nothing changed.")  # fmt: skip
def versions(request, pk):
    return {"versions": telling.versions(request.user, access.open_collection(request.user, pk).pk)}


@door("GET", "collections/<int:pk>/bundles", gives=shapes.thing(bundles=shapes.many(shapes.BUNDLE)),
      group="Collections", about="What plugins keep for a collection, such as decks and coin books.")  # fmt: skip
def bundles(request, pk):
    return {"bundles": telling.bundles_of(request.user, access.open_collection(request.user, pk))}


# ---- things


def _inside(name: str) -> str:
    """What the search page calls a filter."""
    end, dot, rest = name.partition(".")
    if dot and end in ("from", "to"):
        return f"{end}.{_inside(rest)}"
    return "in" if name == "collection" else name.replace("details.", "data.", 1)


def _outside(key: str) -> str:
    return "collection" if key == "in" else telling.name_of(key)


def _found(request, *ours: str) -> Found:
    """What the filters come to. One that doesn't exist is a mistake in the program: leaving it out without a word
    would give it everything."""
    query = request.GET.copy()
    for name in ours:
        query.pop(name, None)
    asking = query.copy()
    asking.clear()
    for name, values in query.lists():
        asking.setlist(_inside(name), values)
    found = Found(request.user, asking)
    known = {"q", "matching", *(one.key for one in found.facets)}
    known |= {f"{end}.{one.key}" for one in found.ranges for end in ("from", "to")}
    wrong = {name: [_("There is no such filter.")] for name in query if _inside(name) not in known or name == "in"}
    wrong |= {
        name: [_("Send a number, or a date such as 2026-01-31.")]
        for name in query
        if name not in wrong and name.partition(".")[0] in ("from", "to")
        and query[name] and _inside(name).partition(".")[2] not in found.between
    }  # fmt: skip
    if wrong:
        raise Wrong(400, "no_such_filter", _("This asks for something that can't be filtered by."), fields=wrong)
    return found


def number_of(request, name: str, usual: int, most: int) -> int:
    text = request.GET.get(name, "")
    found = asked.number(text) if text else usual
    if not 1 <= found <= most:
        says = _("Send a number from 1 to %(most)s.") % {"most": most}
        raise Wrong(400, "wrong_number", says, fields={name: [says]})
    return found


PAGES = (
    Asked("page", "Which page.", NUMBER | {"default": 1}),
    Asked("per_page", "How many things on a page.", NUMBER | {"maximum": MOST, "default": USUAL}),
)


def paged(request, rows, tell) -> dict:
    """One page of these rows, in the shape of shapes.page_of(). *tell* says what an answer has of some of them."""
    page, many = number_of(request, "page", 1, 10**9), number_of(request, "per_page", USUAL, MOST)
    total = len(rows) if isinstance(rows, list) else rows.count()
    pages = max(1, -(-total // many))
    onward = request.GET.copy()
    onward["page"] = page + 1
    return {
        "items": tell(rows[(page - 1) * many : page * many]), "total": total, "page": page, "pages": pages,
        "next": f"{request.path}?{onward.urlencode()}" if page < pages else None,
    }  # fmt: skip


SEARCH = (
    Asked("q", "Words to look for, in any order, or a barcode."),
    Asked("collection", "The number of a collection. Say it again for more than one.", NUMBER),
    Asked("type", "The key of a type. Say it again for more than one."),
    Asked("matching", "A series, theme, genre or other subject: finds all that is about it, of every type."),
    Asked("filters", "Any name that `/items/filters` gives, with one of its values. The same name twice means either "
          "of the two, and different names mean both. For a range, use `from.` and `to.`, as in "
          "`from.year=1990&to.year=1999`.",
          {"type": "object", "additionalProperties": {"type": "string"}}),
)  # fmt: skip


@door("GET", "items", gives=shapes.page_of(shapes.ITEM), group="Things",
      about="Search all that you can see, or fetch things by their number.",
      more="Without anything behind the question mark it gives everything, a page at a time.",
      asks=(*SEARCH,
            Asked("ids", f"The numbers of up to {MOST} things, with commas between them. What you can't see isn't in "
                  "the answer. This goes by itself: it can't be combined with a search."),
            Asked("sort", "The order.", {"type": "string", "enum": sorted(SORTS), "default": "title"}),
            *PAGES))  # fmt: skip
def items(request):
    if "ids" in request.GET:
        return _by_number(request)
    sort = request.GET.get("sort", "title")
    if sort not in SORTS:
        says = _("There is no such order.")
        raise Wrong(400, "no_such_order", says, fields={"sort": [says]})
    found = _found(request, "sort", "page", "per_page")
    return paged(
        request, in_order(found.items, sort), lambda some: _told(request, [one.pk for one in some], found.shelves)
    )


def _told(request, wanted: list[int], shelves) -> list[dict]:
    """In the order that was asked for. Something that went in the meantime isn't there."""
    found = telling.things(request.user, Item.objects.filter(pk__in=wanted), shelves)
    by_number = {one["id"]: one for one in found}
    # Things of their own: those above say what this person may know, and a plugin finds that out by itself.
    asked_about = access.shelve(Item.objects.filter(pk__in=by_number), shelves)
    for number, data in parts.data_of(request, asked_about).items():
        by_number[number]["plugins"] = data
    return [by_number[pk] for pk in wanted if pk in by_number]


def _by_number(request):
    wanted = request.GET["ids"].split(",")
    if len(wanted) > MOST or len(request.GET) > 1 or not all(asked.number(one) for one in wanted):
        says = _("Send up to %(most)s numbers with commas between them, and nothing else.") % {"most": MOST}
        raise Wrong(400, "wrong_numbers", says, fields={"ids": [says]})
    found = _told(request, asked.numbers(wanted), access.shelves_of(request.user))
    return {"items": found, "total": len(found), "page": 1, "pages": 1, "next": None}


@door("GET", "items/filters", gives=shapes.thing(total=shapes.NUMBER, filters=shapes.many(shapes.FILTER),
                                                 ranges=shapes.many(shapes.RANGE)),
      group="Things", about="What a search can be narrowed by, and how many things each value would leave.",
      more="Takes the same search as `/items`, and only gives the filters that would split what it finds. Which there "
      "are depends on the types of your collections.", asks=SEARCH)  # fmt: skip
def filters(request):
    found = _found(request)
    return {
        "total": len(found.items),
        "filters": [
            {
                "name": _outside(one.key), "label": str(one.label),
                "values": [
                    {"value": each.key, "label": str(each.name), "things": each.total, "picked": each.on}
                    for each in choices
                ],
            }
            for one, choices in found.choices()
        ],
        "ranges": [
            {"name": _outside(one.key), "label": str(one.label), "unit": str(one.unit), "dates": one.dates}
            for one in found.ranges
        ],
    }  # fmt: skip


@door("GET", "items/<int:pk>", gives=shapes.ITEM, group="Things", about="One thing.")
def item(request, pk):
    thing = access.open_item(request.user, pk)
    return _told(request, [pk], {thing.collection_id: thing.collection} | _around(request, thing))[0]


def _around(request, thing) -> dict:
    """Only what goes with something in another collection needs the others."""
    return access.shelves_of(request.user) if thing.collection.type.additions else {}


@door("GET", "items/<int:pk>/pictures/<str:name>", gives=None, group="Things",
      about="A picture of a thing, as a JPEG.",
      more="Use the addresses that come with the thing. They never change what they show, so keep what you "
      "fetched.")  # fmt: skip
def picture(request, pk, name):
    return cover_of(access.open_item(request.user, pk), name)


# ---- places


@door("GET", "places", gives=shapes.thing(places=shapes.many(shapes.PLACE)), group="Places",
      about="Your places and those of your family, each followed by what is inside it.")  # fmt: skip
def places(request):
    found = Places(request.user)
    found.count(Item.objects.filter(collection__in=access.shelves_of(request.user)))
    every = list(found)
    prefetch_related_objects(every, "tags")
    return {"places": [telling.place(one) for one in every]}
