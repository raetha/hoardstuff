"""Puts an export back: collections with all that is in them, lists, wish lists and places.

It can run twice, and be cut off at any point and started again. What is here already is recognised, gets what it
lacks and is otherwise left as it is. A thing that came from an export keeps the moment it was first added, and by
that and its title it is known again, on this server or any other.

Whoever brings something back can do with it what they could do by hand and no more. They add to collections they may
add to, and only name other people as a thing's owner where they could pick them in its form."""

import logging
import re
from collections import Counter
from dataclasses import asdict
from types import SimpleNamespace

from django.conf import settings as django_settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone

from hoardstuff import card_games, clock, lookup, packages
from hoardstuff.accounts.models import PREFERENCES, User
from hoardstuff.decks import keeping as decks
from hoardstuff.decks.models import Deck, DeckCard
from hoardstuff.files import keeping
from hoardstuff.files.models import Attachment
from hoardstuff.files.reading import MOST_BYTES
from hoardstuff.groups.models import Group
from hoardstuff.inventory import (
    additions,
    amazon,
    collecting,
    covers,
    details,
    looks,
    places,
    private,
    removing,
    spines,
    tags,
)
from hoardstuff.inventory.forms import FieldRows
from hoardstuff.inventory.home_views import SECTIONS
from hoardstuff.inventory.models import (
    ADDS,
    CHANGES_ALL,
    Addition,
    AdditionList,
    Collection,
    CollectionType,
    Item,
    ItemChange,
    Membership,
    PersonalType,
    Picture,
    SlotBook,
    Tag,
    _without_article,
)
from hoardstuff.inventory.printed_books import by_key
from hoardstuff.lending.models import Loan
from hoardstuff.lists.keeping import Lists, favorites_of, put, tidy
from hoardstuff.lists.models import ListEntry, ThingList
from hoardstuff.lookup.series import plain_title
from hoardstuff.notices import reminding
from hoardstuff.notices.models import Kind
from hoardstuff.plugins import BadFile, Read, Record, Status
from hoardstuff.seeing import keeping as keywords
from hoardstuff.tracking.models import OutsideId, Personal
from hoardstuff.wishes.models import Wish, WishLink, WishList

from .models import Unfilled
from .reading import Export, Part
from .saving import LET_GO, Known, ids_of

log = logging.getLogger(__name__)
NEW = "new"
MOST_BOOKS, MOST_LEFT_OUT = 200, 1500  # coin books in one collection, and places in one
MOST_WITH = 100  # things that one goes with
MOST_NAMED = 20  # things that went wrong and are told by name
SERVICE = r"[a-z0-9_-]{1,30}"
PERSONAL = ("status", "rating", "review", "reads", "times", "pages_read", "seconds_heard")
CHOICES = {
    "language": django_settings.LANGUAGES, "time_zone": clock.ZONES, "hours": clock.HOURS,
    "theme": [*User.Theme.choices, *((key, key) for key in packages.THEMES)],
}  # fmt: skip
KINDS = {kind for kind, _label in FieldRows.KINDS}


class Stopped(Exception):
    """It was called off meanwhile."""


# ---- what in the file is what here


def specs_of(shelf: Part, *, own: bool) -> list[dict]:
    """The fields that a type or its collection's owner added, as CollectionType.fields has them."""
    found = []
    for field in shelf.parts("fields"):
        key, label, kind = field.text("name").removeprefix("details."), field.text("label", 60), field.text("kind")
        if not field.text("name").startswith("details.") or field.true("added_by_owner") != own:
            continue
        if not label or kind not in KINDS or not re.fullmatch(r"(my-)?\w{1,80}", key, re.ASCII):
            continue
        spec = {"key": key, "label": label, "kind": kind}
        if kind == "choice":
            spec["options"] = list(dict.fromkeys(option[:200] for option in field.words("options")))
        found.append(spec | {name: True for name in ("private", "column") if field.true(name)})
    return found[: FieldRows.MOST]


def type_here(kind: Part, specs: list[dict]) -> CollectionType | None:
    """The type that a collection or wish has, if it is here: the same built-in one, or one that people made with
    the same name and fields."""
    slug = kind.code("key", 60)
    found = CollectionType.objects.filter(slug=slug, builtin=True).first()
    if found and kind.raw("built_in") is not False:
        return found
    same = [
        one
        for one in CollectionType.objects.filter(
            builtin=False, name__iexact=kind.text("name", 60), lookup=_lookup(kind)
        )
        if all(any(f["key"] == s["key"] and f["kind"] == s["kind"] for f in one.fields) for s in specs)
    ]
    return min(same, key=lambda one: (one.slug != slug, one.pk), default=None)


def _lookup(kind: Part) -> str:
    found = kind.text("lookup")
    usable = found in CollectionType.Lookup.values and found not in CollectionType.BY_HAND
    return found if usable else CollectionType.Lookup.NONE


def _shown(part: Part) -> dict:
    """How a type or a collection opens, and what it is divided by. A way that its fields don't have does nothing."""
    view = part.text("view")
    return {"view": view if view in CollectionType.View.values else "", "sections": part.text("sections", 100)}


def _make_type(kind: Part, specs: list[dict], person) -> CollectionType:
    shape = kind.text("shape")
    name = kind.text("name", 60) or "Things"
    return CollectionType.objects.create(
        slug=collecting.free_slug(name), name=name, noun=kind.text("noun", 30) or "thing",
        maker_label=kind.text("maker", 30), lookup=_lookup(kind), signable=kind.true("signable"), fields=specs,
        shape=shape if shape in CollectionType.Shape.values else CollectionType.Shape.BOX, created_by=person,
        additions=kind.text("additions", 40), **_shown(kind),
    )  # fmt: skip


def is_mine(export: Export, shelf: Part) -> bool:
    """Whether a collection belonged to whoever made the export."""
    return shelf.text("owner") == export.document.text("exported_by") or "exported_by" not in export.document


def _by_name(people) -> dict:
    """Each by the name that others see. Two with one name can't be told apart, so neither is found."""
    counts = Counter(map(str, people))
    return {str(one): one for one in people if counts[str(one)] == 1}


class Sharing:
    """The people and groups that something was shared with, as far as they are here under the same name."""

    def __init__(self, person):
        self.groups = _by_name(list(Group.objects.filter(people__user=person)))
        self.people = _by_name(list(User.objects.filter(is_active=True).exclude(pk=person.pk)))

    def of(self, part: Part) -> list[tuple]:
        """Each with what the file says about it."""
        found = {}
        for share in part.parts("shared"):
            group = share.text("kind") == "group"
            if who := (self.groups if group else self.people).get(share.text("with")):
                found[group, who.pk] = ({"group" if group else "user": who}, share)
        return list(found.values())

    def everyone(self, export: Export) -> list[str]:
        document = export.document
        parts = [part for part in export.shelves if is_mine(export, part)]
        parts += document.parts("lists") + document.parts("wish_lists")
        return sorted({str(who) for part in parts for target, _share in self.of(part) for who in target.values()})


class _Here:
    """What a collection has already, and which of it each thing in the file is."""

    def __init__(self, shelf, things: list[Part]):
        self.has, self.past = Known(shelf), Known(shelf, among=LET_GO)
        self.left = {item.pk for item in self.past.items}
        waiting, numbered = {}, {}
        for item in [*self.has.items, *self.past.items]:
            waiting.setdefault((self._second(item.added_at), item.title.casefold()), []).append(item)
            numbered[item.pk] = item
        self.exact: dict[int, Item] = {}  # by the thing's place in the list
        taken = set()
        for at, thing in enumerate(things):  # its own number first, which tells two alike apart
            item = numbered.get(thing.whole("id"))
            if item and item.pk not in taken and self._second(item.added_at) == thing.moment("added_at"):
                self.exact[at] = item
                taken.add(item.pk)
        for at, thing in enumerate(things):
            if at in self.exact or not (added := thing.moment("added_at")):
                continue
            alike = waiting.get((added, thing.text("title", 300).casefold()), ())
            if item := next((one for one in alike if one.pk not in taken), None):
                self.exact[at] = item
                taken.add(item.pk)
        self.has.leave_out(taken)
        self.past.leave_out(taken)

    @staticmethod
    def _second(moment):
        return moment.replace(microsecond=0)

    def find(self, at: int, record: Record, whose, gone: bool) -> tuple[Item | None, bool]:
        """The thing here, and whether it surely is the very same one."""
        if item := self.exact.get(at):
            return item, True
        for known in (self.past,) if gone else (self.has, self.past):
            known.whose = whose
            if item := known.take("hoardstuff", record):
                return item, False
        return None, False


# ---- putting it back


class Restorer:
    """Brings an export back for one person. *into* says where each collection goes, by its number in the file: the
    number of one here, or NEW. What isn't named stays out. *made* has the ones started for it by an earlier run."""

    def __init__(
        self, export: Export, person, into: dict[str, str], *, share=False, settings=False, made=None, tell=None
    ):
        self.export, self.person, self.into, self.share = export, person, into, share
        self.settings, self.shelf_of = settings, {}
        self.made = made if made is not None else {}
        self.tell = tell or (lambda done, made: None)
        self.sharing, self.done = Sharing(person), 0
        self.things: dict[int, int] = {}  # the number of each here, by its number in the file
        self.together: list[tuple] = []  # what goes with something, once all of it is here
        self.tagged: dict[str, list[int]] = {}  # from an older export, which only has the names of lists
        self.places = {
            (place.text("family"), tuple(place.words("path"))): place for place in export.document.parts("places")
        }
        self.place_of = {place.whole("id"): place for place in self.places.values()}
        self.placed: dict = {}
        self.old_places = set(places.Place.objects.visible_to(person).values_list("pk", flat=True))
        families = Group.objects.filter(kind=Group.Kind.FAMILY, people__user=person)
        self.families = _by_name(list(families))
        self.outcome = {
            "added": 0, "known": 0, "gone": 0, "left": 0, "strangers": 0, "lists": 0, "wishes": 0,
            "without_pictures": 0, "without_files": 0, "failed": [], "refused": [], "lost": [], "shelves": [],
        }  # fmt: skip

    @property
    def total(self) -> int:
        wishes = sum(len(found.parts("wishes")) for found in self.export.document.parts("wish_lists"))
        return wishes + sum(len(self.export.shelves[int(at)].parts("items")) for at in self.into)

    def run(self) -> dict:
        for at, target in self.into.items():
            self._shelf(at, target, self.export.shelves[int(at)])
        for number, part, new in self.together:
            self._goes_with(number, part, new=new)
        if self.export.document.true("everything"):
            for family, path in self.places:
                self._place(family, path)
        self._lists()
        for found in self.export.document.parts("wish_lists"):
            self._wish_list(found)
        if self.settings:
            self._settings(self.export.document.part("settings"))
        return self.outcome

    def _settings(self, part: Part) -> None:
        """Their theme, clock and the like, and how they arranged their home page. What they chose here stays."""
        person, changed = User.objects.get(pk=self.person.pk), []
        for name in PREFERENCES:
            field, value = User._meta.get_field(name), part.text(name, 60)
            known = {key for key, _label in field.choices or CHOICES[name]}
            if value in known and getattr(person, name) == field.default != value:
                setattr(person, name, value)
                changed.append(name)
        home = part.part("home")
        if home and not person.home:
            person.home = {name: self._keys(home.raw(name)) for name in ("order", "hidden")}
            changed.append("home")
        if changed:
            person.save(update_fields=changed)
        if not person.muted.exists():
            for kind in set(part.words("emails_off")) & set(Kind.values):
                person.muted.get_or_create(kind=kind)

    def _keys(self, listed) -> list[str]:
        """The parts of a home page, by what they are called here. A collection that stayed out isn't one."""
        found = []
        for one in listed if isinstance(listed, list) else []:
            if type(one) is int and one in self.shelf_of:
                found.append(f"shelf-{self.shelf_of[one]}")
            elif isinstance(one, str) and one in SECTIONS:
                found.append(one)
        return list(dict.fromkeys(found))

    def _further(self) -> None:
        self.done += 1
        self.tell(self.done, self.made)  # may raise Stopped

    def _failed(self, name: str) -> None:
        log.exception("something could not be brought back")
        self.outcome["failed"].append(name)

    # ---- a collection

    def _shelf(self, at: str, target: str, part: Part) -> None:
        shelves, fresh = Collection.objects.visible_to(self.person).with_people(), target == NEW
        shelf = shelves.filter(pk=self.made.get(at) if fresh else target).first()
        if shelf is None:
            if not fresh or at in self.made:  # it was removed, or no longer is shared
                self.outcome["left"] += len(part.parts("items"))
                return
            shelf = shelves.get(pk=self._new_shelf(part).pk)
            self.made[at] = shelf.pk
            self.tell(self.done, self.made)
        self.outcome["shelves"].append([shelf.pk, shelf.name])
        self.shelf_of[int(at)] = shelf.pk
        self.shelf, self.fresh, self.role = shelf, fresh, shelf.role_of(self.person)
        self.keys = self._own_fields(part)
        self.fields = details.fields_of(shelf)
        self.described = {field.path: field for field in self.fields if field.described} | {"cover": details.COVER}
        me = {str(self.person): self.person, self.export.document.text("exported_by"): self.person}
        me.pop("", None)
        self.everyone = _by_name(shelf.people) | me
        # Only who may change everything can say that something is someone else's, or that they did something.
        self.names = self.everyone if self.role in CHANGES_ALL else me
        things = part.parts("items")
        self._note_lost(part, things)
        self.here = _Here(shelf, things)
        # A box before what is in it.
        for number, thing in sorted(enumerate(things), key=lambda pair: "box" in pair[1]):
            try:
                self._thing(number, thing)
            except Stopped:
                raise
            except Exception:  # one that can't be saved doesn't keep the rest out
                self._failed(thing.text("title", 300))
            self._further()
        self._series(part)
        self._slot_books(part)
        self._decks(part)

    @transaction.atomic
    def _new_shelf(self, part: Part) -> Collection:
        specs, wall = specs_of(part, own=False), part.text("wall")
        kind = type_here(part.part("type"), specs) or _make_type(part.part("type"), specs, self.person)
        shelf = Collection.objects.create(
            name=part.text("name", 80) or kind.name, type=kind, owner=self.person,
            joint=part.true("belongs_to_everyone"), **({"wall": wall} if wall in looks.WALLS else {}),
            **_shown(part),
        )  # fmt: skip
        if made := part.moment("made_at"):
            Collection.objects.filter(pk=shelf.pk).update(created_at=made)
        if self.share and is_mine(self.export, part):
            for target, share in self.sharing.of(part):
                role = share.text("role")
                role = role if role in Membership.Role.values else Membership.Role.VIEWER
                shelf.memberships.create(role=role, **target)
        return shelf

    def _own_fields(self, part: Part) -> dict[str, str]:
        """What the fields that its owner added are called here, by their name in the file. Those that are missing
        are added, which only the collection's owner can do."""
        found, shelf = {}, self.shelf
        extra = PersonalType.objects.filter(user=shelf.owner, type=shelf.type).first()
        extra = extra or PersonalType(user=shelf.owner, type=shelf.type)
        used, changed = [], False
        for spec in specs_of(part, own=True):
            free = [one for one in extra.fields if one["kind"] == spec["kind"] and one["key"] not in used]
            same = next((one for one in free if one["key"] == spec["key"]), None) or next(
                (one for one in free if one["label"].casefold() == spec["label"].casefold()), None
            )
            if same is None:
                if shelf.owner_id != self.person.pk or len(extra.fields) >= FieldRows.MOST:
                    continue
                same, taken = dict(spec), {one["key"] for one in extra.fields}
                key = base = f"my-{spec['key'].removeprefix('my-')}"
                number = 2
                while key in taken:
                    key, number = f"{base}_{number}", number + 1
                same["key"], changed = key, True
                extra.fields = [*extra.fields, same]
            found[spec["key"]] = same["key"]
            used.append(same["key"])
        if changed:
            extra.save()
            shelf.__dict__.pop("fields", None)
            private.file_again(
                Collection.everything.filter(owner=shelf.owner, type=shelf.type).select_related("type", "owner")
            )
        return found

    def _note_lost(self, part: Part, things: list[Part]) -> None:
        """The fields that this collection has no room for, when something has a value there."""
        here = {field.key for field in self.fields if field.path.startswith("data.")}
        used = {key for thing in things for key in thing.part("details").found}
        labels = {
            field.text("name").removeprefix("details."): field.text("label", 60) for field in part.parts("fields")
        }
        lost = {key for key in used if self.keys.get(key, key) not in here}
        # A key of the owner's own that has no counterpart must not end up in a field that happens to be called so.
        lost |= {spec["key"] for spec in specs_of(part, own=True) if spec["key"] not in self.keys} & used
        self.dropped = lost
        self.outcome["lost"] += sorted(labels.get(key) or key for key in lost)

    def _series(self, part: Part) -> None:
        if self.role not in ADDS:
            return
        for one in part.parts("series"):
            name = one.text("name", 200)
            if not (key := _without_article(name)[:200]):
                continue
            by = "maker" if one.text("by", 10) == "maker" else ""
            row, made = self.shelf.series.get_or_create(series_key=key, by=by, defaults={"name": name})
            if made or self.fresh:
                row.left_out = sorted({*row.left_out, *(key[:300] for key in one.words("left_out")[:1000])})
                row.off = one.true("off")
                row.save(update_fields=["left_out", "off"])

    def _slot_books(self, part: Part) -> None:
        """Coin books and stamp books that aren't here yet, which only who manages the collection can start."""
        if self.role not in CHANGES_ALL:
            return
        here = {(book.printed, "" if book.printed else book.name) for book in self.shelf.slot_books.all()}
        for one in part.parts("slot_books")[:MOST_BOOKS]:
            name, printed = one.text("name", 120), one.code("printed", 40)
            lines = "" if printed else one.text("lines", SlotBook.LONGEST_LINES)
            known = printed in by_key() if printed else name and lines
            if not known or (printed, "" if printed else name) in here:
                continue
            here.add((printed, "" if printed else name))
            book = self.shelf.slot_books.create(
                name=name or printed, printed=printed, maker=one.text("maker", 300),
                face_value=one.text("face_value", 60), lines=lines,
                left_out=[key[:300] for key in one.words("left_out")[:MOST_LEFT_OUT]],
            )  # fmt: skip
            if made := one.moment("made_at"):
                self.shelf.slot_books.filter(pk=book.pk).update(created_at=made)

    def _decks(self, part: Part) -> None:
        """Decks of cards that this person doesn't have here yet, by name. A card that is in a deck here stays there."""
        if self.role not in ADDS or not decks.has_decks(self.shelf):
            return
        here = {(deck.owner_id, deck.name) for deck in self.shelf.decks.all()}
        room = decks.MOST - len(here)
        for one in part.parts("decks"):
            name, named = one.text("name", Deck.LONGEST), one.text("owner")
            if not name or room <= 0 or named and named not in self.names and self.role not in CHANGES_ALL:
                continue
            owner = self.names.get(named, self.person)
            if (owner.pk, name) not in here:
                self._deck(one, name, owner)
                room -= 1

    @transaction.atomic
    def _deck(self, part: Part, name: str, owner) -> None:
        game, its_type = part.text("game", 300), part.text("type", 20)
        deck = self.shelf.decks.create(
            name=name, owner=owner, game=game,
            format=its_type if its_type in {card_games.CUSTOM, *card_games.of(game).deck_types} else "",
            format_name=part.text("type_name", Deck.LONGEST_WORD) if its_type == card_games.CUSTOM else "",
            style=part.text("style", Deck.LONGEST_WORD), note=part.text("note", Deck.LONGEST_NOTE),
            colors=[color for color in card_games.of(game).colors if color in part.words("colors")],
            place=self._where(part),
        )  # fmt: skip
        deck.collection = self.shelf
        if made := part.moment("made_at"):
            self.shelf.decks.filter(pk=deck.pk).update(created_at=made)
        rows = part.parts("cards")
        cards = self.shelf.items.select_related("owner").in_bulk(
            {self.things[number] for row in rows if (number := row.whole("id")) in self.things}
        )
        for row in rows:
            card, board = cards.get(self.things.get(row.whole("id"))), row.text("part", 9)
            if not card or board not in DeckCard.Board.values:
                continue
            card.collection = self.shelf
            if card.can_change(self.person) and decks.put(deck, card, row.whole("count", 9999) or 0, board):
                if added := row.moment("added_at"):
                    deck.cards.filter(item=card, board=board).update(added_at=added)

    # ---- one thing

    def _thing(self, at: int, part: Part) -> None:
        title, gone = part.text("title", 300), part.part("gone")
        if not title:
            self.outcome["left"] += 1
            return
        values = self._values(part)
        named, joint = part.text("owner"), self.shelf.joint
        item, surely = self.here.find(at, self._record(title, part, values), self.everyone.get(named), bool(gone))
        if item is None:
            if named and named not in self.names and self.role not in CHANGES_ALL or self.role not in ADDS:
                self.outcome["left"] += 1  # someone else's, in a collection that isn't this person's to fill
                return
            whose = self.names.get(named, self.person) if named else None
            if whose is None and not joint and self.shelf.owner_id != self.person.pk:
                whose = self.person
            self.outcome["strangers"] += bool(named) and named not in self.names
            item = self._add(part, values, whose)
            self.outcome["added"] += 1
            new = surely = True
        else:
            item, new = Item.everything.get(pk=item.pk), False  # someone may have changed it since the start
            item.collection = self.shelf
            self.outcome["known"] += 1
            self._mine(item, part)
        if number := part.whole("id"):
            self.things[number] = item.pk
        if "lists" not in self.export.document:
            for name in part.part("yours").words("lists"):
                self.tagged.setdefault(name, []).append(item.pk)
        if item.pk in self.here.left and not gone:
            self.outcome["gone"] += 1  # they let go of it since
            return
        if new or item.can_change(self.person):
            if part.parts("goes_with") or part.part("additions"):
                self.together.append((item.pk, part, new))
            pictures = self._pictures(item, part, new=new)
            self._spine(item, part.part("spine"), new=new)
            for word in part.part("keywords").words("taken_away"):
                keywords.drop(item, word)
            if surely:
                self._history(item, part, pictures)
            if not new:
                self._fill_blanks(item, part, values)
            if private.knows(item, self.person):
                self._loans(item, part)
                self._files(item, part)
                self._tags(item, part)
        if new and (changed := part.moment("changed_at")):
            Item.everything.filter(pk=item.pk).update(changed_at=changed)

    def _values(self, part: Part) -> dict:
        """What the file says a thing is and about this copy, by path."""
        found = {}
        there = {
            self.keys.get(key, key): one for key, one in part.part("details").found.items() if key not in self.dropped
        }
        for field in self.fields:
            if field.path == "owner":
                continue
            if field.path.startswith("data."):
                value = self._described(field, there.get(field.key))
            elif field.path == "year":
                value = part.whole("year", 2999)
            elif field.path == "copies":
                value = part.whole("copies", 9999)
            elif field.described or field.kind in ("choice", "long"):
                value = self._described(field, part.raw(field.path))
            else:
                match field.kind:
                    case "money":
                        value = part.money(field.path)
                    case "date":
                        value = part.day(field.path)
                    case "tick":
                        value = part.true(field.path) or None
                    case _:
                        value = part.text(field.path, Item._meta.get_field(field.path).max_length) or None
            if value is not None:
                found[field.path] = value
        if "valued_on" in found and "value" not in found:
            del found["valued_on"]
        return found

    @staticmethod
    def _described(field: details.Field, value):
        """A value as details.tidy has it. A choice that its field no longer offers was theirs all the same."""
        if isinstance(value, list):
            value = [one for one in value if isinstance(one, str | int | float)] if field.kind == "list" else None
        elif not isinstance(value, str | int | float) or isinstance(value, bool):
            return None
        if field.path == "year":
            return value if type(value) is int and 0 < value < 3000 else None
        kept = details.tidy(field, value)
        if kept is None and field.kind == "choice" and field.path.startswith("data.") and value:
            return str(value).strip()[: details.LONGEST_TEXT] or None
        return kept

    @staticmethod
    def _source(part: Part) -> tuple[str, str]:
        source = part.part("source")
        key, number = source.code("key", 30), source.code("id")
        return (key, number) if key and number and re.fullmatch(SERVICE, key) else ("", "")

    def _record(self, title: str, part: Part, values: dict) -> Record:
        """What saving.Known needs to tell whether it is here."""
        source, number = self._source(part)
        data = {path[5:]: value for path, value in values.items() if path.startswith("data.")}
        return Record(
            title=title, maker=values.get("maker", ""), year=values.get("year"),
            identifier=values.get("identifier", ""), owned=True,
            data=data, ids=ids_of(SimpleNamespace(source=source, source_id=number, data=data)),
        )  # fmt: skip

    @transaction.atomic
    def _add(self, part: Part, values: dict, whose) -> Item:
        shelf = self.shelf
        item = Item(collection=shelf, added_by=self.names.get(part.text("added_by")) or self.person)
        if whose != shelf.owner or shelf.joint:
            item.owner = whose
        if (box := self._box(part, whose)) is not None:
            item.box = box
        for path, value in values.items():
            details.write(item, path, value)
        if place := self._where(part):
            item.place = place
        item.same_as = part.text("same_as", 200)
        self._sourced(item, part)
        if item.source or "changed_here" in part.part("source"):
            details.save(item, details.snapshot(item))
        else:
            details.save(item, before={}, by=self.person)
        gone = part.part("gone")
        if (how := gone.text("how")) in Item.Gone.values:
            removing.was_gone(item, how, on=gone.day("on"), to=gone.text("to", 120), got=gone.money("got"))
        if added := part.moment("added_at"):
            Item.everything.filter(pk=item.pk).update(added_at=added)
            item.added_at = added
        self._mine(item, part)
        return item

    def _box(self, part: Part, whose) -> Item | None:
        """The box it is in, if it can go in there: see boxes.can_go_in."""
        number = self.things.get(part.part("box").whole("id"))
        box = number and Item.everything.filter(pk=number, collection=self.shelf, box=None, binned_at=None).first()
        if not box:
            return None
        box.collection = self.shelf
        mine = whose if self.shelf.joint else whose or self.shelf.owner
        return box if box.belongs_to == mine and box.can_change(self.person) else None

    def _sourced(self, item: Item, part: Part) -> None:
        """Whose word each detail is: see details.py."""
        source = part.part("source")
        item.source, item.source_id = self._source(part)
        item.edited = sorted({path for path in map(self._path, source.words("changed_here")) if path})
        if not item.source:
            return
        item.source_url = source.address("url")
        item.checked_at = source.moment("checked_at") or item.added_at
        says = source.part("says")
        found = {path: self._described(self.described[path], says.raw(name)) for name in says.found
                 if (path := self._path(name)) and path != "cover"}  # fmt: skip
        found["cover"] = says.address("cover")
        item.synced = {path: value for path, value in found.items() if value}

    def _path(self, name: str) -> str:
        """The path here of a detail in the file, or nothing."""
        key = name.removeprefix("details.")
        if key != name:
            if key in self.dropped:
                return ""
            name = f"data.{self.keys.get(key, key)}"
        return name if name in self.described else ""

    def _fill_blanks(self, item: Item, part: Part, values: dict) -> None:
        """Adds what a thing here doesn't have. What it has is never replaced."""
        knows = private.knows(item, self.person)
        new = {
            path: value
            for path, value in values.items()
            if details.read(item, path) in (None, False) and (knows or path in self.described)
        }
        place = self._where(part) if knows and not item.place_id and not item.box_id else None
        if not new and not place:
            return
        with details.changing(item, by=self.person):
            for path, value in new.items():
                details.write(item, path, value)
            item.place = place or item.place

    @transaction.atomic
    def _goes_with(self, number: int, part: Part, *, new: bool) -> None:
        """What it is an expansion of. What was said about that here stays."""
        item = Item.objects.filter(pk=number).select_related("collection__type", "collection__owner", "owner").first()
        if item is None or not item.collection.type.additions:
            return
        for one in part.parts("goes_with")[:MOST_WITH]:
            title, apart = one.text("title", 300), one.true("apart")
            base = Item.objects.filter(pk=self.things.get(one.whole("id")) or 0).select_related("collection").first()
            there = item.belongs_with.filter(base=base).first() if base else None
            if not title or there and not new:
                continue
            if base and additions.join(item, base):
                if apart:
                    additions.part(item, base)
                continue
            key = plain_title(title)[:200]
            if not base and not item.belongs_with.filter(key=key).exists():
                source, known = one.code("source", 30), one.code("source_id")
                source = source if known and re.fullmatch(SERVICE, source) else ""
                Addition.objects.create(
                    item=item, title=title, source=source, source_id=known[:80] if source else "", apart=apart
                )
        additions.settle(item)  # with what was here before
        if told := part.part("additions"):
            row, made = AdditionList.objects.get_or_create(item=item)
            if made or new:
                row.left_out = sorted({*row.left_out, *(key[:300] for key in told.words("left_out")[:1000])})
                row.off = told.true("off")
                row.save(update_fields=["left_out", "off"])

    # ---- what belongs to a thing

    def _mine(self, item: Item, part: Part) -> None:
        """What this person makes of it, and what their other services know it by. What is said here stays."""
        yours = part.part("yours")
        status, rating = yours.text("status"), yours.money("rating", 6)
        record = Record(
            title="", status=Status(status) if status in list(Status) else None,
            rating=rating if rating and rating <= 5 else None, review=yours.text("review"),
            reads=[Read(read.day("started"), read.day("finished")) for read in yours.parts("reads")[:1000]],
            read_count=yours.whole("times", 32767) or 0, pages_read=yours.whole("pages_read"),
            seconds_heard=yours.whole("seconds_heard"),
        )  # fmt: skip
        said = Personal()
        if said.take(record):
            mine = Personal.objects.filter(item=item, user=self.person).first()
            mine = mine or Personal(item=item, user=self.person)
            for name in PERSONAL:
                setattr(mine, name, getattr(mine, name) or getattr(said, name))
            mine.save()
        numbers = yours.part("numbers")
        for service in numbers.found:
            if re.fullmatch(SERVICE, service) and (number := numbers.code(service)):
                OutsideId.objects.get_or_create(
                    item=item, user=self.person, service=service, defaults={"remote_id": number}
                )

    def _loans(self, item: Item, part: Part) -> None:
        there = {(loan.who, loan.lent_on) for loan in item.loans.select_related("borrower")}
        for one in reversed(part.parts("loans")):
            who, lent_on = one.text("to", Loan.LONGEST_NAME), one.day("lent_on")
            if not who or not lent_on or (who, lent_on) in there:
                continue
            there.add((who, lent_on))
            borrower, due_on = self.names.get(who), one.day("due_on")
            today = timezone.localdate()  # nobody gets an email again about what was due before it came back
            Loan.objects.create(
                item=item, borrower=borrower, name="" if borrower else who, lent_on=lent_on,
                copies=min(one.whole("copies", 9999) or 1, item.copies), due_on=due_on,
                soon_for=due_on if due_on and due_on <= today + reminding.AHEAD else None,
                late_for=due_on if due_on and due_on < today else None,
                returned_on=one.day("returned_on"), note=one.text("note", Loan.LONGEST_NOTE),
            )  # fmt: skip

    def _pictures(self, item: Item, part: Part, *, new: bool) -> dict[str, str]:
        """Adds the pictures it doesn't have yet, and says what each is called here."""
        here = list(item.pictures.all())
        by_name = {one.name: one for one in here}
        alike = {(one.added_at.replace(microsecond=0), one.width, one.height): one for one in here}
        sourced, found, lacking = any(one.source_url for one in here), {}, []
        for one in part.parts("pictures"):
            name, added = f"{one.code('id', 36)}.jpg", one.moment("added_at")
            url = one.address("source_url")
            if same := by_name.get(name) or alike.get((added, one.whole("width"), one.whole("height"))):
                found[name] = same.name
                continue
            if url and sourced or len(here) + len(found) >= 2 * covers.MOST:
                continue
            picture = self._picture(one, covers.read)
            if picture is None:
                self.outcome["without_pictures"] += 1
                lacking.append((one, url))
                continue
            by = self.names.get(one.text("added_by"))
            cut = one.text("cut") if one.text("cut") in Picture.Cut else ""
            kept = covers.add(item, picture, by=by, source_url=url, caption=one.text("caption", 120), cut=cut)
            found[name] = kept.name
            if added:
                Picture.objects.filter(pk=kept.pk).update(added_at=added)
            if one.true("cover") and not item.cover:
                if new:  # whose choice that was is known already
                    covers.show(item, kept)
                else:
                    covers.choose(item, kept)
                item.save()
        if new and any(one.true("cover") for one, _url in lacking):
            item.edited = [path for path in item.edited if path != "cover"]
            item.synced = {path: value for path, value in item.synced.items() if path != "cover"}
            item.save()
            if any(url for _one, url in lacking) and item.source in lookup.asked_again() and not item.gone:
                Unfilled.objects.get_or_create(item=item, defaults={"user": self.person})
        return found

    def _picture(self, part: Part, read):
        """The picture a part of the export names, or None when it isn't there or is damaged."""
        raw = self.export.file(part.text("file"), covers.MAX_BYTES)
        try:
            return read(raw) if raw else None
        except covers.BadPicture:
            return None

    def _spine(self, item: Item, part: Part, *, new: bool) -> None:
        if item.spine or not part or item.spine_own and not new:
            return
        own = part.true("own")
        if not part.text("file") and not part.true("left_out"):
            if new and own:
                spines.stay_drawn(item)
            return
        if spine := self._picture(part, spines.read):
            spines.keep(item, spine, own=own)
        elif own:  # a source can be asked for its own again
            self.outcome["without_pictures"] += 1

    @transaction.atomic
    def _history(self, item: Item, part: Part, pictures: dict[str, str]) -> None:
        if any(self.described.keys() & values for values in item.changes.values_list("values", flat=True)):
            return
        for one in reversed(part.parts("history")):
            values = {}
            for name, pair in ((name, one.part("changes").part(name)) for name in one.part("changes").found):
                if not (path := self._path(name)):
                    continue
                if path == "cover":
                    both = [pictures.get(f"{pair.raw(when)}.jpg") for when in ("was", "now")]
                else:
                    both = [self._described(self.described[path], pair.raw(when)) for when in ("was", "now")]
                if both[0] != both[1]:
                    values[path] = both
            at, source = one.moment("at"), one.code("source_key", 30)
            if values and at:
                kept = item.changes.create(by=self.names.get(one.text("by")), source=source, values=values)
                ItemChange.objects.filter(pk=kept.pk).update(at=at)

    def _files(self, item: Item, part: Part) -> None:
        there = {(one.title, one.added_at.replace(microsecond=0)) for one in item.attachments.all()}
        for one in part.parts("files"):
            name, added, what = one.text("name", 120), one.moment("added_at"), one.text("what")
            if (name, added) in there:
                continue
            content = self.export.file(one.text("file"), MOST_BYTES)
            if content is None:
                self.outcome["without_files"] += 1
                continue
            what = what if what in Attachment.What.values else Attachment.What.OTHER
            upload = SimpleUploadedFile(name or "file", content)
            try:
                kept = keeping.add(item, upload, by=self.person, what=what, shared=one.true("shared"))
            except BadFile as exc:
                self.outcome["refused"].append(f"{item.title}, {name}: {exc}")
                continue
            if added:
                Attachment.objects.filter(pk=kept.pk).update(added_at=added)

    def _tags(self, holder, part: Part) -> None:
        """The codes on a thing or place, unless something of theirs has one by now."""
        there = set(holder.tags.values_list("code", flat=True))
        for one in part.parts("tags")[: tags.MOST]:
            code, added = one.text("code", Tag.LONGEST), one.moment("added_at")
            if not code or code in there:
                continue
            try:
                kept = tags.put_on(self.person, holder, code)
            except tags.BadTag as exc:
                self.outcome["refused"].append(f"{tags.called(holder)}: {exc}")
                continue
            if added:
                holder.tags.filter(code=kept).update(added_at=added)

    # ---- places

    def _where(self, part: Part):
        if place := self.place_of.get(part.whole("place_id")):
            return self._place(place.text("family"), tuple(place.words("path")))
        path = tuple(part.words("place"))
        return self._place(None, path) if path else None

    def _place(self, family: str | None, path: tuple):
        """The place here, made if it is missing. One of a family that this person isn't in is theirs alone, so that
        nobody sees it who didn't before. None is an older export, which doesn't say."""
        if (family, path) not in self.placed:
            if family is None:
                holder = places.usual_holder(self.person)
            else:
                holder = self.families.get(family, self.person)
            around = self._place(family, path[:-1]) if len(path) > 1 else None
            found = places.from_a_list(" > ".join(path), holder)
            told = self.places.get((family, path), Part())
            self._label(found, told.text("code"))
            note = told.text("note", places.Place.LONGEST_NOTE)
            if found and note and not found.note and found != around:
                found.note = note
                found.save(update_fields=["note"])
            if found and found != around:
                self._tags(found, told)
            self.placed[family, path] = found
        return self.placed[family, path]

    def _label(self, place, code: str) -> None:
        """Gives a place that was made for this the code it had, so that the label on the box still opens it."""
        kind = places.Place
        if not place or place.pk in self.old_places or not re.fullmatch(f"[{kind.LETTERS}]{{{kind.CODE}}}", code):
            return
        if not kind.objects.filter(code=code).exists():
            place.code = code
            place.save(update_fields=["code"])
        self.old_places.add(place.pk)

    # ---- lists and wish lists

    def _lists(self) -> None:
        document = self.export.document
        for part in document.parts("lists"):
            when = {self.things[n]: thing.moment("added_at") for thing in part.parts("things")
                    if (n := thing.whole("id")) in self.things}  # fmt: skip
            name = tidy(part.text("name"))
            if name and (when or document.true("everything")):
                self._fill_list(self._list(name, part), when)
        lists = Lists(self.person)
        for name, items in self.tagged.items():
            if found := lists.named(name):
                self._fill_list(found, dict.fromkeys(items))

    def _list(self, name: str, part: Part) -> ThingList:
        if part.true("favorites"):
            there = ThingList.objects.filter(owner=self.person, favorites=True).exists()
            return favorites_of(self.person) if there else self._start(ThingList, name, part, favorites=True)
        known = {one.name.casefold(): one for one in ThingList.objects.filter(owner=self.person, favorites=None)}
        return known.get(name.casefold()) or self._start(ThingList, name, part)

    def _start(self, model, name: str, part: Part, **more):
        wall = part.text("wall")
        with transaction.atomic():
            found = model.objects.create(
                owner=self.person, name=name, note=part.text("note", 2000), **more,
                **({"wall": wall} if wall in looks.WALLS else {}),
            )  # fmt: skip
            if made := part.moment("made_at"):
                model.objects.filter(pk=found.pk).update(created_at=made)
            if self.share:
                for target, share in self.sharing.of(part):
                    adds = {"adds": share.text("role") == "add"} if model is ThingList else {}
                    found.memberships.create(**target, **adds)
        return found

    @transaction.atomic
    def _fill_list(self, found: ThingList, when: dict) -> None:
        there = set(found.entries.values_list("item_id", flat=True))
        put(found, [number for number in when if number not in there])
        rows = [row for row in found.entries.exclude(item__in=there) if when.get(row.item_id)] if when else []
        for row in rows:
            row.added_at = when[row.item_id]
        ListEntry.objects.bulk_update(rows, ["added_at"], batch_size=200)
        self.outcome["lists"] += 1

    def _wish_list(self, part: Part) -> None:
        name = tidy(part.text("name"))
        if not name:
            return
        known = {one.name.casefold(): one for one in WishList.objects.filter(owner=self.person)}
        found = known.get(name.casefold()) or self._start(WishList, name, part, gifts=part.raw("gifts") is not False)
        there = {(title.casefold(), maker.casefold()) for title, maker in found.wishes.values_list("title", "maker")}
        for one in part.parts("wishes"):
            title, maker = one.text("title", 300), one.text("maker", 300)
            if title and (title.casefold(), maker.casefold()) not in there:
                try:
                    self._wish(found, title, maker, one)
                    self.outcome["wishes"] += 1
                except Exception:
                    self._failed(title)
            self._further()

    def _wish(self, found: WishList, title: str, maker: str, part: Part) -> None:
        kind = part.part("type")
        if kind:
            kind = type_here(kind, []) or _make_type(kind, [], self.person)
        wish = Wish(
            list=found, type=kind or None, title=title, maker=maker, year=part.whole("year", 2999),
            identifier=part.text("identifier", 60), note=part.text("note", 1000),
            count=part.whole("count", Wish.MOST) or 1,
            most_wanted=part.true("most_wanted"), found=_candidate(part.part("found")), got_at=part.moment("got_at"),
        )  # fmt: skip
        if raw := self.export.file(part.text("picture"), covers.MAX_BYTES):
            try:
                wish.show(covers.read(raw))
            except covers.BadPicture:
                pass
        with transaction.atomic():
            wish.save()
            if added := part.moment("added_at"):
                Wish.objects.filter(pk=wish.pk).update(added_at=added)
            for link in part.parts("links")[:50]:
                if url := link.address("url", 1000):
                    currency = link.text("currency")
                    WishLink.objects.create(
                        wish=wish, url=url, shop=link.text("shop", 80), price=link.money("price"),
                        currency=currency if re.fullmatch("[A-Z]{3}", currency) else "",
                        priced_at=link.moment("seen_at"),
                    )  # fmt: skip


def _candidate(part: Part) -> dict:
    """What a lookup found, for a wish that came from one."""
    if not part.text("title"):
        return {}
    data, platforms = part.part("data").found, part.part("platforms")
    return asdict(
        lookup.Candidate(
            title=part.text("title", 300), source=part.code("source", 30), source_id=part.code("source_id"),
            maker=part.text("maker", 300), year=part.whole("year", 2999), identifier=part.text("identifier", 60),
            amazon=amazon.parse(part.text("amazon", 200)),
            data=data, series=part.text("series", 200), series_number=part.text("series_number", 20),
            cover_url=part.address("cover_url"), cover_full=part.address("cover_full"),
            source_url=part.address("source_url"), exact=part.true("exact"),
            platforms={name: platforms.whole(name, 2999) for name in platforms.found}, show=part.true("show"),
            whole=part.true("whole"),
            finishes=[one[:60] for one in part.words("finishes")[:10]],
            extends=[
                {"title": one.text("title", 300), "source_id": one.code("source_id")} for one in part.parts("extends")
            ],
        )
    )  # fmt: skip
