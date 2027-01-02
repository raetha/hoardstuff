"""Collections, things and the rest as one person may see them, as plain data.

What they may not know is taken away here in the same order and by the same modules as for a page: places.py,
private.py, values.py and loans.py. Nothing here is translated, except for the labels of types: a thing says the same in
every language, so that its version does too."""

import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal

from django.db.models import Prefetch
from django.urls import reverse

from hoardstuff import extras, kept, lookup
from hoardstuff.bundles import keeping as bundles
from hoardstuff.bundles import kinds
from hoardstuff.inventory import details, private, values
from hoardstuff.inventory.access import shelve, shelves_of
from hoardstuff.inventory.additions import BASE_HERE
from hoardstuff.inventory.models import Addition, Collection, Item
from hoardstuff.inventory.places import Places
from hoardstuff.inventory.wording import said
from hoardstuff.lending import loans
from hoardstuff.lists.keeping import by_item
from hoardstuff.tracking.models import WORDS, Personal

from . import ROOT

PRIVATE = ("acquired_on", "store", "price", "value", "valued_on", "notes")
OPEN = ("title", "maker", "year", "identifier", "amazon", "series", "series_number", "condition", "copies", "signed",
        "signed_by")  # fmt: skip


def plain(value):
    """A value as JSON has it."""
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    return float(value) if isinstance(value, Decimal) else value


def person(one) -> dict | None:
    return {"id": one.pk, "name": str(one)} if one else None


def labelled(word: str, label: str) -> dict:
    return {"value": word, "label": label}


def name_of(path: str) -> str:
    """How the API names a detail. Exports do the same."""
    return path.replace("data.", "details.", 1)


# ---- types and collections


def field(one: details.Field) -> dict:
    return {
        "name": name_of(one.path), "label": labelled(one.label, one.called), "kind": one.kind,
        "options": [_option(one, word) for word in one.options],
        "unit": labelled(one.unit, one.unit_called) if one.unit else None,
        "private": one.private, "about_copy": not one.described,
    }  # fmt: skip


def _option(one: details.Field, word: str) -> dict:
    if one.path == "condition":  # the only one of our own, which is kept as a key
        return {"value": word, "label": str(Item.Condition(word).label)}
    return labelled(word, one.choice(word))


def fields_of(shelf) -> list[dict]:
    """What can be filled in. How a series' seasons are written is said by its kind."""
    return [field(one) for one in details.fields_of(shelf)]


def kind(one) -> dict:
    bare = Collection(type=one)
    bare.fields = one.fields  # without what some owner added
    statuses = [{"value": key, "label": str(word)} for key, word in WORDS.get(one.has.progress, {}).items()]
    return {
        "key": one.slug, "name": labelled(one.name, said(one.name, one)),
        "noun": one.noun, "built_in": one.builtin, "lookup": one.lookup,
        "shape": one.shape, "offered": one.offered, "statuses": statuses, "fields": fields_of(bare),
    }  # fmt: skip


def collection(shelf, things: int, *, whole: bool = False) -> dict:
    """One with its role, as access.py gives it."""
    found = {
        "id": shelf.pk, "name": shelf.name, "type": shelf.type.slug, "owner": person(shelf.owner), "role": shelf.role,
        "belongs_to_everyone": shelf.joint, "color": shelf.wall, "things": things,
        "created_at": plain(shelf.created_at), "page": reverse("collection", args=[shelf.pk]),
    }  # fmt: skip
    return found | ({"fields": fields_of(shelf)} if whole else {})


def place(one) -> dict:
    return {
        "id": one.pk, "name": one.name, "path": [step.name for step in one.trail],
        "inside": one.trail[-2].pk if len(one.trail) > 1 else None, "family": person(one.family), "note": one.note,
        "code": one.code, "tags": [tag.code for tag in one.tags.all()], "things": one.total,
    }  # fmt: skip


def _where(thing) -> dict | None:
    return {"id": thing.where.pk, "path": [step.name for step in thing.where.trail]} if thing.where else None


# ---- things


def _with_all(items, user):
    return items.select_related("owner", "added_by", "box", "keywords").prefetch_related(
        "pictures",
        "tags",
        "attachments__file",
        Prefetch("personal", Personal.objects.filter(user=user), to_attr="of_asker"),
    )


def things(user, items, shelves: dict) -> list[dict]:
    """Things, as a query, for someone who can see all of *shelves*. Leaves out what is in no such collection."""
    found = shelve(_with_all(items.filter(collection__in=list(shelves)), user), shelves)
    if not found:
        return []
    places = Places(user)
    places.tell(*found)
    private.withhold(user, *found)
    values.tell(user, *found)
    loans.tell(user, *found)
    rows, numbers = bundles.rows_of(found), {item.pk for item in found}
    along: dict[int, list[int]] = {}
    told = Addition.objects.filter(apart=False, base__collection__in=list(shelves), **BASE_HERE).order_by("base_id")
    told = told.filter(item__collection__in={item.collection_id for item in found if item.collection.type.additions})
    for item, base in told.values_list("item_id", "base_id"):
        if item in numbers:
            along.setdefault(item, []).append(base)
    lists = by_item(user) if extras.is_on("lists") else {}
    inside: dict[int, list[int]] = {}
    for box, item in Item.objects.filter(box__in=numbers).order_by("pk").values_list("box", "pk"):
        inside.setdefault(box, []).append(item)
    return [
        _thing(
            user, places, item, rows.get(item.pk, ()), along.get(item.pk, []), lists.get(item.pk, ()),
            inside.get(item.pk, []),
        )
        for item in found
    ]  # fmt: skip


def _thing(user, places, item, rows, along, lists, inside) -> dict:
    known = private.knows(item, user)
    found = {"id": item.pk, "collection": item.collection_id, "type": item.collection.type.slug}
    found |= {name: getattr(item, name) for name in OPEN}
    found["details"] = _details(item)
    found["owner"], found["withheld"] = person(item.belongs_to), item.withheld
    if known:
        found |= {name: plain(getattr(item, name)) for name in PRIVATE}
        found["worth"] = _worth(item)
        found["tags"] = [tag.code for tag in item.tags.all()]
    found["place"] = _where(item)
    found["box"] = {"id": item.box_id, "title": item.box.title} if item.box else None
    found["contents"], found["goes_with"] = inside, along
    found["lent"] = {"copies": item.lent.out, "loans": [_loan(loan) for loan in item.lent.loans]} if item.lent else None
    found["yours"] = _yours(item) | {"lists": [{"id": one.pk, "name": one.name} for one in lists]}
    found["held_in"] = [
        {
            "bundle": row.bundle_id, "plugin": row.bundle.plugin, "kind": row.bundle.kind, "name": row.bundle.name,
            "part": row.part, "count": row.count,
        }
        for row in rows
    ]  # fmt: skip
    found["pictures"] = [_picture(item, one) for one in item.pictures.all()]
    found["files"] = [_file(item, one) for one in item.attachments.all() if known or one.shared]
    found["spine"] = {"address": _address(item, item.spine), "ratio": item.spine_ratio} if item.spine else None
    seen = getattr(item, "keywords", None)
    found["keywords"] = list(seen.listed) if seen else []
    found["source"] = None
    if item.source:
        name = lookup.source_name(item.source)
        found["source"] = {"key": item.source, "name": name, "id": item.source_id, "url": item.source_url}
    found |= {"added_at": plain(item.added_at), "added_by": person(item.added_by), "changed_at": plain(item.changed_at)}
    found["can"] = {"change": item.can_change(user), "move": item.can_move(user)}
    found["can"]["place"] = item.box_id is None and places.can_tell(item)
    lending = extras.is_on("loans")
    found["can"]["lend"] = lending and known and (item.lent is None or item.lent.free > 0)
    found["can"]["ask"] = lending and loans.can_ask(item, user)
    found["page"] = reverse("item", args=[item.pk])
    found["version"] = _version(found)
    return found


def _details(item) -> dict:
    """What its collection's fields have. After a move there can be more, which shows nowhere."""
    keys = [spec["key"] for spec in item.collection.fields]
    return {key: item.data[key] for key in keys if item.data.get(key) not in (None, "", [])}


def _version(found: dict) -> str:
    return hashlib.blake2b(json.dumps(found, sort_keys=True).encode(), digest_size=12).hexdigest()


def _worth(item) -> dict | None:
    if item.worth is None:
        return None
    price = None if item.value is not None else item.market
    return {
        "amount": plain(item.worth), "on": plain(item.worth_on),
        "source": lookup.source_name(price.source) if price else None, "url": price.url if price else "",
    }  # fmt: skip


def _loan(loan) -> dict:
    return {
        "id": loan.pk, "to": str(loan.who), "copies": loan.copies, "lent_on": plain(loan.lent_on),
        "due_on": plain(loan.due_on),
    }  # fmt: skip


def loan(one, *, kept: bool, seen: bool = True) -> dict:
    """*kept* for who keeps track of it, and *seen* when they can open the thing."""
    found = {
        "id": one.pk, "item": one.item_id if seen else None, "title": one.item.called,
        "owner": person(one.item.belongs_to), "borrower": person(one.borrower), "name": one.name, "copies": one.copies,
        "lent_on": plain(one.lent_on), "due_on": plain(one.due_on), "returned_on": plain(one.returned_on),
        "days_late": one.late,
    }  # fmt: skip
    return found | ({"note": one.note} if kept else {})


def borrow_request(one) -> dict:
    return {
        "id": one.pk, "item": one.item_id, "title": one.item.called, "person": person(one.user),
        "message": one.message, "asked_at": plain(one.asked_at), "answer": one.answer or None,
        "answered_by": person(one.answered_by), "reply": one.reply,
    }  # fmt: skip


def _yours(item) -> dict:
    mine = item.of_asker[0] if item.of_asker else Personal()
    return {
        "status": mine.status, "rating": plain(mine.rating), "review": mine.review, "times": mine.times,
        "reads": mine.reads, "pages_read": mine.pages_read, "seconds_heard": mine.seconds_heard,
    }  # fmt: skip


def _address(item, name: str) -> str:
    return f"/{ROOT}items/{item.pk}/pictures/{name}"


def _picture(item, one) -> dict:
    return {
        "name": one.name, "address": _address(item, one.name), "medium": _address(item, one.medium),
        "small": _address(item, one.small), "caption": one.caption, "width": one.width, "height": one.height,
        "cover": one.name == item.cover, "own": not one.source_url,
    }  # fmt: skip


def _file(item, one) -> dict:
    return {
        "id": one.pk, "title": one.title, "what": one.what, "kind": one.file.kind, "size": one.file.size,
        "shared": one.shared, "address": f"/{ROOT}items/{item.pk}/files/{one.pk}", "added_at": plain(one.added_at),
    }  # fmt: skip


@kept.until_changed(most=8)
def versions(user, number: int) -> dict[str, str]:
    """The version of everything in a collection, so that a program with a copy knows what to fetch again. A thing that
    isn't there was removed or moved, or isn't for them any more. The caller made sure that they can open it."""
    shelves = shelves_of(user)
    return {str(one["id"]): one["version"] for one in things(user, Item.objects.filter(collection=number), shelves)}


# ---- what the sources know


def found(one, *, of: str = "") -> dict:
    """What a source found. *of* is the key of the type that its details are for, when that is known."""
    owned = getattr(one, "owned", None)
    return {
        "found": one.signed, "type": of or None, "title": one.called, "maker": one.maker, "year": one.year,
        "identifier": one.identifier, "series": one.series, "series_number": one.series_number, "edition": one.summary,
        "details": one.data, "picture": one.cover_url or None,
        "source": {"key": one.source, "name": one.source_name, "credit": one.credit, "url": one.source_url},
        "exact": one.exact, "finishes": list(one.finishes), "is_series": one.show, "has_editions": one.has_editions,
        "how_to_tell": one.how_to_tell, "owned": owned.pk if owned else None,
        "others": [other.pk for other in getattr(one, "others", ())],
    }  # fmt: skip


# ---- lists


def _sizes(name: str, address) -> dict | None:
    """The addresses of a cover in its three sizes. *address* makes one from the name of a file."""
    if not name:
        return None
    stem = name.removesuffix(".jpg")
    return {size: address(f"{stem}{end}.jpg") for size, end in (("address", ""), ("medium", "-m"), ("small", "-s"))}


def _named_list(one, user) -> dict:
    """What a list and a wish list have in common."""
    found = {
        "id": one.pk, "name": one.name, "note": one.note, "color": one.wall, "owner": person(one.owner),
        "created_at": plain(one.created_at), "page": one.href,
    }  # fmt: skip
    if one.owner_id == user.pk:
        found |= {"shared_with": [str(who) for who in one.shared_with], "has_public_link": bool(one.public_token)}
    return found


def thing_list(one, user, things: int, *, adds: bool) -> dict:
    role = "owner" if one.owner_id == user.pk else "add" if adds else "look"
    return _named_list(one, user) | {"favorites": bool(one.favorites), "role": role, "things": things}


def listed(one, number: int) -> dict:
    """A thing in a list, once Showing has made it ready and told who added it."""
    return {
        "item": one.pk, "type": one.collection.type.slug, "title": one.called, "maker": one.maker, "year": one.year,
        "cover": _sizes(one.cover, lambda name: f"/{ROOT}lists/{number}/items/{one.pk}/pictures/{name}"),
        "added_by": person(one.listed_by), "only_here": bool(one.door), "can_take_out": one.can_take_out,
        "page": one.href,
    }  # fmt: skip


def wish_list(one, user, wishes: int) -> dict:
    return _named_list(one, user) | {"gifts": one.gifts, "wishes": wishes}


def wish(one, *, marks: bool) -> dict:
    """*marks* says whether gifts.tell() was asked what others will give. It never is for the list's owner."""
    found = {
        "id": one.pk, "type": one.type.slug if one.type else None, "title": one.title, "maker": one.maker,
        "year": one.year, "identifier": one.identifier, "edition": one.summary, "copies": one.count, "note": one.note,
        "most_wanted": one.most_wanted,
        "cover": _sizes(one.cover, lambda name: f"/{ROOT}wish-lists/{one.list_id}/wishes/{one.pk}/pictures/{name}"),
        "links": [_wish_link(link) for link in one.links.all()], "added_at": plain(one.added_at),
        "got_at": plain(one.got_at), "page": one.href,
    }  # fmt: skip
    if marks:
        found["gifts"] = {"taken": one.taken, "left": one.left, "yours": one.yours, "others": one.givers}
    return found


def _wish_link(link) -> dict:
    return {
        "id": link.pk, "name": link.name, "url": link.url, "price": plain(link.price),
        "currency": link.currency or None, "priced_at": plain(link.priced_at),
    }  # fmt: skip


# ---- what plugins keep


def bundles_of(user, shelf) -> list[dict]:
    here = [one.plugin for one in kinds.every() if one.fits(shelf)]
    found = list(shelf.bundles.filter(plugin__in=here).select_related("owner").order_by("pk"))
    for one in found:
        one.collection = shelf
    Places(user).tell(*found)
    inside = bundles.inside_all(found)
    return [
        {
            "id": one.pk, "plugin": one.plugin, "kind": one.kind, "name": one.name, "owner": person(one.owner),
            "place": _where(one), "data": one.data, "created_at": plain(one.created_at),
            "things": [{"item": row.item_id, "part": row.part, "count": row.count} for row in inside[one.pk]],
        }
        for one in found
    ]  # fmt: skip
