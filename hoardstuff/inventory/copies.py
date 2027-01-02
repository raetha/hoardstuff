"""Having the same thing more than once: two copies in one collection, or one here and one in a collection that
someone else shares.

Copies that don't differ are one item with a count. Any other copy is an item of its own, and same() tells whether
two items are copies of one edition or only editions of one work. That is worked out when it is asked, so nothing
needs to be kept in step. Callers only ever compare things that the person asking may see.

Of a card people care about each copy: its corners, its finish, its grade. So the copies of one printing are shown
together, on the card's page and as one tile in its collection, although each is still an item (one_card, piles)."""

import hashlib
from collections import Counter, defaultdict
from decimal import Decimal

from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import F, Max, Min, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext as _

from . import additions, covers, details, history, identifiers, seasons
from .access import shelve
from .models import Item, Place, _plain

MOST = 9999
# What tells two editions of a work apart, when both say it. None of these is ever private in a built-in type.
TELLING = (
    "format", "platform", "edition", "publisher", "label", "catalogue_number", "country", "region", "published", "file",
    "language", "finish", "set_number", "parallel", "grade", "certificate_number", "medium", "size", seasons.FIELD,
)  # fmt: skip
UNTITLED = {"untitled", "no title", "unknown", "sans titre", "ohne titel", "sin título", "senza titolo"}


def title_tells(kind, title: str) -> bool:
    """Whether two things of this type with one title and maker are the same work. Jewelry is only called what it is,
    such as pearl earrings, and many artworks have no title at all."""
    tells = kind.has.named_by_title
    return tells == "always" or tells == "titled" and title.strip(" .()[]").casefold() not in UNTITLED


def _traits(item) -> tuple:
    """Everything same() looks at."""
    data = (item.data.get(key) for key in TELLING)
    told = (str(value).strip().casefold() if value not in (None, "", []) else "" for value in data)
    return (
        item.identifier,
        item.source,
        item.source_id,
        item.work_key,
        item.year,
        _plain(item.sort_title),
        item.series_number,
        *told,
    )


def _alike(one: tuple, other: tuple) -> bool:
    (number, source, source_id, work, *rest), (number2, source2, source_id2, work2, *rest2) = one, other
    if work != work2 and (work.startswith("apart|") or work2.startswith("apart|")):
        return False  # someone said so
    if number and number == number2 and identifiers.is_isbn(number):
        return True
    from_one = bool(source and source_id and source == source2 and source_id2)
    if from_one and source_id != source_id2:
        return False  # also when they came in one box, with one barcode
    if number and number2:
        return number == number2
    if not from_one and not (work and work == work2):
        return False
    return not any(a and b and a != b for a, b in zip(rest, rest2, strict=True))


def same(one, other) -> bool:
    """Whether two things of one type are copies of the same edition. When nothing tells them apart, they are."""
    return _alike(_traits(one), _traits(other))


def _near(kind, number, source, source_id, work) -> list[tuple]:
    """What two copies have at least one of in common. Without any, two things that look the same may still be two
    different ones."""
    known = (("number", number), ("source", source, source_id), ("work", work))
    return [(kind, *key) for key in known if key[-1]]


def mark(items) -> None:
    """Notes on each thing whether its owner has another copy of it, and whether someone else has one, as far as
    these things tell."""
    # Most things have nothing in common with any other, and then there is nothing to compare.
    keys = [
        _near(item.collection.type_id, item.identifier, item.source, item.source_id, item.work_key) for item in items
    ]
    times = Counter(key for some in keys for key in some)
    several = []
    for item, some in zip(items, keys, strict=True):
        item.again, item.elsewhere = item.copies > 1, False
        if any(times[key] > 1 for key in some):
            several.append((item, (item.collection.type_id, *_traits(item))))
    kinds, near = {}, defaultdict(set)
    for item, traits in several:
        whose = item.belongs_to
        kinds.setdefault(traits, Counter())[whose.pk if whose else None] += 1
    for traits in kinds:
        for key in _near(*traits[:5]):
            near[key].add(traits)
    reached = {}
    for traits, owners in kinds.items():
        found = Counter(owners)
        for other in set().union(*(near[key] for key in _near(*traits[:5]))) - {traits}:
            if _alike(traits[1:], other[1:]):
                found += kinds[other]
        reached[traits] = found
    for item, traits in several:
        found, whose = reached[traits], item.belongs_to
        own = found[whose.pk if whose else None]
        item.again = item.copies > 1 or own > 1
        item.elsewhere = found.total() > own


def near(item) -> Q:
    """What to ask the database for before same() decides: editions of one work, and things with one barcode."""
    found = Q(pk=None)
    if item.work_key:
        found |= Q(work_key=item.work_key)
    if item.identifier:
        found |= Q(identifier=item.identifier)
    if item.card_key:
        found |= Q(card_key=item.card_key)
    return found


# ---- the copies of one card


def card_key(item) -> str:
    """Item.card_key: which printing a card is. Empty when that can't be told, since two that only share a name can be
    different cards."""
    if not item.collection.type.has.one_card or item.work_key.startswith("apart|"):
        return ""
    if item.source and item.source_id:
        return f"{item.source}|{item.source_id}"
    # No source knows this one. Its finish, language and grade are about the copy, but a parallel is another card.
    number, parallel = (
        str(said or "").strip().casefold() for said in (item.series_number, item.data.get("parallel"))
    )  # fmt: skip
    if not item.work_key or not number or not (item.series_key or item.year):
        return ""
    parts = "\n".join([item.work_key, item.series_key, number, str(item.year or ""), parallel])
    return f"|{hashlib.sha256(parts.encode()).hexdigest()}"


def one_card(one, other) -> bool:
    """Whether two things are copies of one printing of a card, also when one is a foil or graded."""
    return bool(one.card_key) and one.card_key == other.card_key


def _by_whose(items, shelf):
    """These things with whose each is, as a number: 0 for what is everyone's."""
    return items.annotate(whose_it_is=Coalesce("owner_id", Value(0 if shelf.joint else shelf.owner_id)))


def piles(items, shelf, *, newest: bool = False):
    """The things of a collection, with only one for all copies that someone has of a card: the first one, or the
    *newest*. A public page can't show the others on the card's page, so there each stays."""
    if not shelf.type.has.one_card or shelf.public:
        return items
    kept = Max if newest else Min
    alike = _by_whose(items.order_by().exclude(card_key=""), shelf).values("card_key", "whose_it_is")
    return items.filter(Q(card_key="") | Q(pk__in=alike.annotate(kept=kept("pk")).values("kept")))


def tell_piled(items, among, shelf) -> None:
    """Notes on each thing of piles(among) how many copies it stands for."""
    if not shelf.type.has.one_card or shelf.public:
        return
    keys = {item.card_key for item in items} - {""}
    found = _by_whose(among.order_by().filter(card_key__in=keys), shelf).values("card_key", "whose_it_is")
    many = {(row["card_key"], row["whose_it_is"]): row["many"] for row in found.annotate(many=Sum("copies"))}
    for item in items:
        whose = item.owner_id or (0 if shelf.joint else shelf.owner_id)
        item.piled = many.get((item.card_key, whose), 0)


def own_photos(item, pictures=None) -> list:
    """The photos that someone took of this very copy of a card. A card that no source has a picture of is shown by
    one of them, and that one is still of this copy."""
    pictures = item.pictures.all() if pictures is None else pictures
    return [picture for picture in pictures if not picture.source_url]


def has_own_photo(item) -> bool:
    """Whether this card is one that someone photographed. No other can be counted with it: nobody could tell which of
    them is in the photo."""
    return item.collection.type.has.one_card and bool(own_photos(item))


def alike(item, many: int, place: Place | None, *, by, noted: bool = True) -> Item | None:
    """The copies of this card in that place which *many* more of it can be counted with. With *noted* only when they
    have the same notes, and otherwise also without any."""
    there = Item.objects.filter(collection=item.collection_id, card_key=item.card_key, place=place, box=None)
    for other in there.exclude(card_key="").exclude(pk=item.pk).select_related("owner").order_by("pk"):
        other.collection = item.collection
        if other.copies + many <= MOST and may_join(item, other, by) and _just_like(item, other, noted=noted):
            return other
    return None


def _just_like(item, other, *, noted: bool = True) -> bool:
    """Whether nothing but its place sets another copy of this card apart. Nobody is asked, so what only one of them
    says counts too: a foil isn't one of those that don't say."""
    if not same(item, other) or has_own_photo(other) or (item.value is None) != (other.value is None):
        return False
    typed = {*item.edited, *other.edited}
    for field in details.fields_of(item.collection):
        path, about_it = field.path, field.part in ("thing", "details") and not field.private
        if path in ADDED_UP and path != "notes" or about_it and path not in typed:
            continue
        one, two = details.read(item, path) or None, details.read(other, path) or None
        if one != two and (noted or about_it or two is not None):
            return False
    return True


def any_of(item) -> list[Item]:
    """The copies of a card that are as good as these, wherever they are, these among them. Those without a place come
    first. A copy that has its own photo is only ever itself."""
    if not item.card_key or item.box_id or has_own_photo(item):
        return [item]
    others = Item.objects.filter(collection=item.collection_id, card_key=item.card_key, owner=item.owner_id, box=None)
    found = [item]
    for other in others.exclude(pk=item.pk).select_related("owner").prefetch_related("pictures"):
        other.collection = item.collection
        if _just_like(item, other):
            found.append(other)
    return sorted(found, key=lambda one: (one.place_id is not None, one != item, one.pk))


def _whose(user, whose) -> str:
    if whose is None:
        return _("Everyone's")
    return _("Yours") if whose == user else _("%(person)s's") % {"person": whose}


def tell_whose(user, *items) -> None:
    """Says whose each thing is, where that isn't obvious: in a collection with several people, or someone else's."""
    several = {}
    for item in items:
        shelf = item.collection
        if shelf.pk not in several:
            several[shelf.pk] = shelf.owner_id != user.pk or len(shelf.people) > 1
        if several[shelf.pk]:
            whose = item.belongs_to
            item.whose = _whose(user, whose)


# ---- while adding


def find(user, shelf, shelves, candidates, whose) -> None:
    """Marks the lookup results that someone has. *shelves* are the collections of this type that *user* sees, by
    number, and *whose* is who the next thing will belong to, None for everyone.

    `owned` is their own copy in this collection, `one_more` says whether that copy can simply be counted twice, and
    `others` are the copies of other people and those in other collections."""
    shelves = shelves | {shelf.pk: shelf}
    known = _known(shelves, candidates)
    whose = whose or (None if shelf.joint else shelf.owner)
    for found in candidates:
        same = [item for item in known if _is(item, found)]
        # The very edition first, when the source only knows the work.
        same.sort(key=lambda item: item.identifier != found.identifier)
        own = [item for item in same if item.collection_id == shelf.pk and item.belongs_to in (whose, None)]
        found.owned = own[0] if own else None
        found.one_more = bool(own) and _counts(user, own[0], found)
        # A card in another finish is a copy of its own, so all of those are named.
        found.others = [*(own[1:] if found.finishes else []), *(item for item in same if item not in own)][:3]


def _counts(user, item, found) -> bool:
    """Whether the lookup result can simply be one more of this thing."""
    return bool(
        not found.platforms and not found.show and not item.box_id and item.can_change(user)
        and seasons.read(item.data) == (found.data.get(seasons.FIELD) or [])
        and (not found.identifier or item.identifier in ("", found.identifier))
        and not has_own_photo(item)
    )  # fmt: skip


def in_finish(user, shelf, found, finish: str, whose) -> Item | None:
    """The copy of this card that this person has here in that finish, if one more can be counted on it."""
    whose = whose or (None if shelf.joint else shelf.owner)
    for item in _known({shelf.pk: shelf}, [found]):
        if (item.data.get("finish") or "") == finish and item.belongs_to in (whose, None) and _is(item, found):
            if _counts(user, item, found):
                return item
    return None


def counts_with(user, shelf, found, finish: str, whose) -> Item | None:
    """The copy of this card here that one more can be counted on without asking: of a card, nothing else tells two
    copies apart when they are added."""
    if found.finishes:
        return in_finish(user, shelf, found, finish, whose)
    if not shelf.type.has.one_card:
        return None
    find(user, shelf, {}, [found], whose)
    return found.owned if found.one_more else None


def _series(source_id: str) -> str:
    """The number of a whole series, from that of one of its seasons."""
    return source_id.partition("@")[0]


def find_anywhere(user, shelves, candidates) -> None:
    """Marks the lookup results that someone has in any of these collections, as `others`."""
    known = _known(shelves, candidates)
    for found in candidates:
        found.others = [item for item in known if _is(item, found) and item.belongs_to in (user, None)][:3]


def _known(shelves: dict, candidates) -> list[Item]:
    """The things in these collections that could be one of the lookup results."""
    wanted = Q(pk=None)
    for found in candidates:
        wanted |= _found_as(found)
    known = Item.objects.filter(wanted, collection__in=shelves).select_related("owner")
    return shelve(known.order_by("pk"), shelves)


def _found_as(found) -> Q:
    asked = Q(source=found.source, source_id=found.source_id) if found.source_id else Q(pk=None)
    if found.platforms:
        asked |= Q(source=found.source, source_id__startswith=f"{found.source_id}@")
    if found.source_id and (found.show or found.data.get(seasons.FIELD)):
        whole = _series(found.source_id)
        asked |= Q(source=found.source) & (Q(source_id=whole) | Q(source_id__startswith=f"{whole}@"))
    if found.identifier:
        asked |= Q(identifier=found.identifier)
    return asked


def _is(item, found) -> bool:
    if found.identifier and item.identifier == found.identifier:
        return True
    if not found.source_id or item.source != found.source:
        return False
    wanted = found.data.get(seasons.FIELD)
    if (found.show or wanted) and _series(item.source_id) == _series(found.source_id):
        return found.show or set(wanted) <= set(seasons.read(item.data))
    return item.source_id == found.source_id or (
        bool(found.platforms) and item.source_id.startswith(f"{found.source_id}@")
    )


# ---- one more, or one apart


def count_more(item, many: int = 1) -> None:
    """One more copy that is just like it, or several."""
    if item.box_id:
        return  # it goes with its box
    from hoardstuff.bundles import keeping as bundles

    history.watch(item)
    if item.card_key:
        bundles.settle(item)
    # Counted by the database, so that two people adding one at the same time make two.
    Item.objects.filter(Q(pk=item.pk) | Q(box=item.pk), copies__lte=MOST - many).update(copies=F("copies") + many)
    item.refresh_from_db(fields=["copies"])


def start_like(item, other, *, by) -> None:
    """Begins another copy of the same thing: all that it is, and nothing about the copy or its owner's own fields."""
    if other.collection.type_id != item.collection.type_id:
        return
    fields = details.fields_of(item.collection)
    paths = {field.path for field in fields if field.part in ("thing", "details") and not field.private}
    for path in paths:
        details.write(item, path, details.read(other, path))
    if other.can_change(by):  # it can name something that only they may know of
        item.same_as = other.same_as
    for name in ("source", "source_id", "source_url", "checked_at"):
        setattr(item, name, getattr(other, name))
    paths.add("cover")
    item.synced = {path: value for path, value in other.synced.items() if path in paths}
    item.edited = [path for path in other.edited if path in paths]


@transaction.atomic
def set_apart(item, *, by, count: int = 1) -> Item | None:
    """Takes one copy, or more, out of a count, as a thing of its own that can then differ. It takes its share of the
    price and of what they are worth."""
    item = Item.objects.select_for_update().select_related("collection__type").get(pk=item.pk)
    if not 0 < count < item.copies or item.box_id:
        return None
    from hoardstuff.bundles import keeping as bundles
    from hoardstuff.files import keeping as files

    apart = _twin(item, by=by)
    apart.copies = count
    for name in ("price", "value"):
        if (whole := getattr(item, name)) is not None:
            share = _share(whole, count, item.copies)
            setattr(apart, name, share)
            setattr(item, name, whole - share)
    history.watch(item)
    item.copies -= count
    item.save()
    apart.save()
    history.made(apart, of=item.pk)
    history.note(item, "apart", None, apart.pk)
    copy_cover(apart, item)
    files.copy_all(apart, item)  # the receipt was for all of them
    additions.copy(apart, item)
    bundles.split(item, apart)
    for thing in item.contents.all():
        inside = _twin(thing, by=by)
        inside.box = apart
        inside.save()
        copy_cover(inside, thing)
        files.copy_all(inside, thing)
    return apart


@transaction.atomic
def hand_over(item, other, count: int) -> None:
    """Counts some copies with another item from now on, that differs in nothing but its place. They take along their
    share of the price and of what they are worth."""
    both = {one.pk: one for one in Item.objects.select_for_update().filter(pk__in=[item.pk, other.pk]).order_by("pk")}
    if len(both) < 2 or not 0 < count < both[item.pk].copies:
        return
    from hoardstuff.bundles import keeping as bundles

    one, two = both[item.pk], both[other.pk]
    bundles.settle(two)
    for name in ("price", "value"):
        if (whole := getattr(one, name)) is not None:
            share = _share(whole, count, one.copies)
            setattr(one, name, whole - share)
            setattr(two, name, (getattr(two, name) or 0) + share)
    two.valued_on = min(filter(None, (one.valued_on, two.valued_on)), default=None)
    one.copies, two.copies = one.copies - count, two.copies + count
    one.save()
    two.save()


def _share(whole: Decimal, count: int, copies: int) -> Decimal:
    return (whole * count / copies).quantize(Decimal("0.01"))


def can_join(item, other, user) -> bool:
    """Whether someone may count two copies as one thing. What sets them apart is for differences() to say."""
    if not same(item, other) or not may_join(item, other, user):
        return False
    return not has_own_photo(item) and not has_own_photo(other)


def tell_joinable(item, others, user, seen) -> None:
    """Says of each of these as `can_join` what can_join() would, but asks the database only once. *seen* are the
    places.Places of this person. Fetch the pictures of cards before it."""
    could = set()
    if not has_own_photo(item) and not seen.hides(item):
        for other in others:
            if same(item, other) and _go_together(item, other, user) and not has_own_photo(other):
                if not seen.hides(other):
                    could.add(other.pk)
    if could:
        boxes = set(Item.everything.filter(box__in=[item.pk, *could]).values_list("box", flat=True))
        could = set() if item.pk in boxes else could - boxes
    for other in others:
        other.can_join = other.pk in could


def _go_together(item, other, user) -> bool:
    """What the two themselves say about whether this person may count them as one."""
    if item.pk == other.pk or item.collection_id != other.collection_id or item.belongs_to != other.belongs_to:
        return False
    if item.box_id or other.box_id or item.copies + other.copies > MOST:
        return False
    return item.can_change(user) and other.can_change(user)


def may_join(item, other, user) -> bool:
    """The same for two that are known to be copies of one edition."""
    if not _go_together(item, other, user):
        return False
    # Someone who may not know of a place isn't to hear that the two are in different ones.
    kept = {thing.place_id for thing in (item, other)} - {None}
    if kept and Place.objects.visible_to(user).filter(pk__in=kept).count() < len(kept):
        return False
    return not Item.everything.filter(box__in=[item.pk, other.pk]).exists()


# What join() adds up or puts together, so that it may differ.
ADDED_UP = ("owner", "copies", "price", "value", "valued_on", "notes")


def differences(item, other) -> list[str]:
    """The names of what is noted differently about two copies, and would be lost if they became one. What one of
    them doesn't say is no difference, and neither is what only a source said."""
    typed = {*item.edited, *other.edited}
    found = []
    for field in [*details.fields_of(item.collection), details.PLACE]:
        if field.path in ADDED_UP:
            continue
        one, two = details.read(item, field.path), details.read(other, field.path)
        if field.part in ("thing", "details") and field.path not in typed and not field.private:
            continue
        if one not in (None, False) and two not in (None, False) and one != two:
            found.append(field.called)
    if (item.value is None) != (other.value is None):  # the sum would be of only some of them
        found.append(_("Worth now"))
    return found


@transaction.atomic
def join(item, other, *, by, **more) -> list[str]:
    """Counts another copy with this one, which takes over all that it had. The opposite of set_apart(). When
    something differs nothing is done, and it says what.

    Where it can be undone, the other one stays for a while as it was, out of sight, and the history keeps the numbers
    of the rows that moved. part() is the opposite. *more* is kept with them."""
    from hoardstuff.bundles import keeping as bundles
    from hoardstuff.files.models import Attachment
    from hoardstuff.tracking import joining

    from . import removing

    kept = {one.pk: one for one in Item.objects.select_for_update().filter(pk__in=[item.pk, other.pk]).order_by("pk")}
    if len(kept) < 2:
        return []
    shelf, item, other = item.collection, kept[item.pk], kept[other.pk]
    item.collection = other.collection = shelf
    if differ := differences(item, other):
        return differ
    before, before_edited = details.snapshot(item), item.edited
    for field in [*details.fields_of(shelf), details.PLACE]:
        if field.path in ADDED_UP or details.read(item, field.path) not in (None, False):
            continue
        if value := details.read(other, field.path):
            details.write(item, field.path, value)
    for name in ("price", "value"):
        if known := [one for one in (getattr(item, name), getattr(other, name)) if one is not None]:
            setattr(item, name, sum(known))
    item.valued_on = min(filter(None, (item.valued_on, other.valued_on)), default=None)
    if other.notes != item.notes:
        item.notes = "\n".join(filter(None, (item.notes, other.notes)))
    for one in (item, other):
        bundles.settle(one)
    moved = more | {"other": other.pk, "added_at": item.added_at.isoformat(), "edited": list(before_edited)}
    item.copies += other.copies
    item.added_at = min(item.added_at, other.added_at)
    moved["pictures"] = _join_pictures(item, other)
    details.save(item, before, by=by)
    moved |= joining.join(item, other)
    # Not to be in the way of one that the other has: these were removed.
    Attachment.everything.filter(item=item, file__in=other.attachments.values("file")).exclude(dropped_at=None).delete()
    for rows, once in (
        ("tags", "key"), ("attachments", "file_id"), ("list_entries", "list_id"), ("borrow_requests", "user_id"),
        ("loans", None),
    ):  # fmt: skip
        mine, theirs = getattr(item, rows), getattr(other, rows).all()
        if once:
            theirs = theirs.exclude(**{f"{once}__in": list(mine.values_list(once, flat=True))})
        moved[rows] = list(theirs.values_list("pk", flat=True))
        theirs.model.objects.filter(pk__in=moved[rows]).update(item=item)
    moved["additions"] = additions.take_over(item, other)
    moved["inside"] = bundles.take_over(item, other)
    other = Item.objects.get(pk=other.pk)  # as it is now, without what was moved
    if history.is_kept():
        history.note(item, "joined", None, moved)
        removing.wait_as_joined(other)
    else:
        other.delete()
    return []


def part(item, moved: dict) -> Item | None:
    """Makes a copy that join() counted with this one a thing of its own again, with all that was its own then. What
    was put together from both, undoing.py puts back. None when it is gone for good."""
    from hoardstuff.bundles import keeping as bundles
    from hoardstuff.seeing import keeping
    from hoardstuff.tracking import joining

    other = Item.joined.select_for_update().filter(pk=moved["other"]).first()
    if other is None or other.copies >= item.copies:
        return None
    bundles.settle(item)
    item.copies -= other.copies
    item.added_at = parse_datetime(moved["added_at"])
    item.save()
    if (other.collection_id, other.owner_id) != (item.collection_id, item.owner_id):  # it went there with this one
        other.place_id = item.place_id
    other.collection, other.owner = item.collection, item.owner
    other.gone, other.gone_on = "", None
    other.save()
    for rows in ("pictures", "tags", "attachments", "list_entries", "borrow_requests", "loans"):
        model = getattr(item, rows).model
        model._base_manager.filter(pk__in=moved[rows], item=item).update(item=other)
    item.additions.filter(pk__in=moved["additions"]).update(base=other)
    bundles.give_back(item, other, moved["inside"])
    joining.part(item, other, moved)
    keeping.settle([item.pk, other.pk])
    kept = {name: moved[name] for name in ("other", "place", "rows", "removed") if name in moved}
    history.note(item, "joined", kept, None)
    return other


def _join_pictures(item, other) -> list[int]:
    """Moves the pictures that this one doesn't have, and gives their numbers. A copy that was set apart has the same
    cover."""
    here, moved = list(item.pictures.all()), []
    for picture in other.pictures.all():
        if picture.source_url and any(one.source_url for one in here):
            continue
        if any(_same_picture(one, picture) for one in here):
            continue
        type(picture).objects.filter(pk=picture.pk).update(item=item)
        moved.append(picture.pk)
        if not item.cover and picture.name == other.cover:
            covers.show(item, picture)
    if not item.spine and not item.spine_own:
        from . import spines

        spines.copy(item, other)
    return moved


def _same_picture(one, other) -> bool:
    if (one.width, one.height, one.color) != (other.width, other.height, other.color):
        return False
    try:
        with default_storage.open(covers.path(one.name)) as first, default_storage.open(covers.path(other.name)) as two:
            return first.read() == two.read()
    except FileNotFoundError:
        return False


def _twin(item, *, by) -> Item:
    """One copy with everything that is noted about it, not saved yet."""
    twin = Item(collection=item.collection, added_by=by)
    kept = {
        "id", "collection", "box", "added_by", "added_at", "changed_at", "copies", "cover", "cover_color",
        "spine", "spine_ratio",
    }  # fmt: skip
    for field in Item._meta.concrete_fields:
        if field.name not in kept:
            setattr(twin, field.attname, getattr(item, field.attname))
    return twin


def copy_cover(item, other) -> None:
    """Gives a saved thing the cover and the spine of another one."""
    from . import spines

    shown = other.pictures.filter(name=other.cover).first() if other.cover else None
    if shown and (picture := covers.copy(shown, item)):
        covers.show(item, picture)
        item.save()
    spines.copy(item, other)
