"""Where things are kept, and who may know.

Always reach a thing's place through Places(user): it holds only the places that person may see, so whatever
it doesn't know stays unsaid. An item's own `place` says nothing about who is asking."""

import re

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.functional import cached_property
from django.utils.translation import gettext as _

from hoardstuff.asked import number
from hoardstuff.groups.models import Group, GroupMember
from hoardstuff.together import Clash, held

from .models import ADDS, Item, Place

BETWEEN = " › "
DEEPEST = 10


class BadPlace(ValueError):
    """Says what is wrong with a place someone typed."""


def split(text: str) -> list[str]:
    """The names in "House > Study > Shelf 2", from the outside in. A slash needs spaces: "TV/games room" is one."""
    names = [" ".join(name.split()) for name in re.split(r"[>›\n]|\s/\s", text)]
    names = [name for name in names if name]
    if len(names) > DEEPEST:
        raise BadPlace(_("That is more than %(deepest)s places inside each other.") % {"deepest": DEEPEST})
    if any(len(name) > Place.LONGEST for name in names):
        raise BadPlace(_("Keep each name under %(longest)s letters.") % {"longest": Place.LONGEST})
    return names


def hold(*holders) -> None:
    """Nobody else can change the places of these people and families until the transaction is over. What is inside
    what is only right when one person at a time says so: two could each put a place inside the other's."""
    for model in (Group, get_user_model()):  # always in this order, so that two don't wait for each other
        numbers = {holder.pk for holder in holders if isinstance(holder, model)}
        if numbers:
            list(held(model.objects.filter(pk__in=numbers).order_by("pk")))


@transaction.atomic
def from_text(text: str, holder, inside: Place | None = None) -> Place | None:
    """The place a text names, made where it is missing. *holder*, a person or a family, only counts for one
    that isn't inside another."""
    names = split(text)
    if names:
        hold((inside.family or inside.user) if inside else holder)
        if inside:
            inside = Place.objects.filter(pk=inside.pk).first()  # as it is now
            if inside is None:
                raise Clash
    found = inside
    for name in names:
        whose = found.whose if found else Place.held_by(holder)
        same = Place.objects.filter(parent=found, name__iexact=name, **whose).first()
        found = same or Place.objects.create(parent=found, name=name, **whose)
    return found


def from_a_list(text: str, holder) -> Place | None:
    """The place a list from elsewhere names. A text that can't be one is kept whole in the note of a place with
    a shorter name, and never with the thing, where others could read it."""
    try:
        return from_text(text, holder)
    except BadPlace:
        text, whose = " ".join(text.split()), Place.held_by(holder)
        name, note = f"{text[: Place.LONGEST - 1]}…", text[: Place.LONGEST_NOTE]
        return Place.objects.filter(parent=None, name=name, note=note, **whose).first() or Place.objects.create(
            name=name, note=note, **whose
        )


def usual_holder(user):
    """Who a new place is for unless someone says otherwise: their family, when there is just one."""
    families = list(Group.objects.filter(kind=Group.Kind.FAMILY, people__user=user)[:2])
    return families[0] if len(families) == 1 else user


class Places:
    """The places one person may see: their own, and those of the families they are in. With *change*, they are held
    until the transaction is over, for changing what is inside what."""

    def __init__(self, user, *, change: bool = False):
        self.user = user
        if change:
            hold(user, *Group.objects.filter(kind=Group.Kind.FAMILY, people__user=user))
        self._known = {place.pk: place for place in Place.objects.visible_to(user).select_related("family", "user")}
        self._inside: dict[int | None, list[Place]] = {}
        for place in self._known.values():
            self._inside.setdefault(place.parent_id if place.parent_id in self._known else None, []).append(place)
        self.all: list[Place] = []  # each one followed by what is inside it
        self._lay_out(None, [])

    def _lay_out(self, parent, trail):
        for place in self._inside.get(parent, []):
            place.trail = [*trail, place]
            place.path = BETWEEN.join(step.name for step in place.trail)
            self.all.append(place)
            self._lay_out(place.pk, place.trail)

    def __iter__(self):
        return iter(self.all)

    def __len__(self):
        return len(self.all)

    def get(self, pk) -> Place | None:
        """The place with this number, which may come straight from a request."""
        return self._known.get(number(str(pk or "")))

    def labelled(self, code: str) -> Place | None:
        """The place whose label has this code."""
        return next((place for place in self.all if place.code == code.upper()), None)

    def within(self, place) -> list[Place]:
        """The place and everything inside it."""
        return [other for other in self.all if place in other.trail]

    def inside(self, place) -> list[Place]:
        """What is directly in it."""
        return self._inside.get(place.pk, [])

    def tell(self, *items) -> None:
        """Gives each thing `where`: its place, or None when it has none this person may see."""
        for item in items:
            item.where = self._known.get(item.place_id)

    def hides(self, item) -> bool:
        return item.place_id is not None and item.place_id not in self._known

    def can_put(self, item) -> bool:
        """Whether this person may say where it is. Where someone else's family keeps it isn't theirs to replace,
        unless the thing is."""
        return item.can_change(self.user) and (not self.hides(item) or item.belongs_to == self.user)

    @cached_property
    def _families(self) -> dict[int, set[int]]:
        """The families that this person shares with each person in them, themselves included."""
        found = {}
        family = {"group__kind": Group.Kind.FAMILY, "group__people__user": self.user}
        for person, group in GroupMember.objects.filter(**family).values_list("user_id", "group_id"):
            found.setdefault(person, set()).add(group)
        return found

    def _told_by(self, item) -> set[int]:
        """The families in whose places this person may say a thing is, though it isn't theirs to change: those they
        are in with its owner, who then sees it too. None for who only looks, or when it is somewhere they can't see."""
        if self.hides(item) or item.collection.role_of(self.user) not in ADDS:
            return set()
        return self._families.get((item.belongs_to or item.collection.owner).pk, set())

    def can_tell(self, item) -> bool:
        """Whether this person may say where it is, though maybe no more than that."""
        return self.can_put(item) or bool(self._told_by(item))

    def can_put_in(self, item, place: Place | None) -> bool:
        """Whether this person may say that it is in this place now. In a family, that isn't only for its owner."""
        return self.can_put(item) or place is not None and place.family_id in self._told_by(item)

    def open_to(self, item) -> list[Place]:
        """Every place that they may say it is in."""
        if self.can_put(item):
            return self.all
        families = self._told_by(item)
        return [place for place in self.all if place.family_id in families]

    def called(self, word: str) -> Q:
        """Things in a place with this word in its name, or inside one."""
        return Q(place__in=[place.pk for place in self.all if word in place.path.lower()])

    def without(self) -> Q:
        """Things with no place, as far as this person can tell."""
        return Q(place=None) | ~Q(place__in=self._known)

    def used_by(self, items) -> list[Place]:
        """The places these things are in, and the ones around them."""
        used = set(items.filter(place__in=self._known).order_by().values_list("place_id", flat=True).distinct())
        around = {step.pk for place in self.all if place.pk in used for step in place.trail}
        return [place for place in self.all if place.pk in around]

    def count(self, items) -> None:
        """Gives each place `total`: how many of these things are in it or inside it."""
        for place in self.all:
            place.total = 0
        rows = items.filter(place__in=self._known, box=None).order_by().values_list("place_id").annotate(n=Count("pk"))
        for pk, n in rows:
            for step in self._known[pk].trail:
                step.total += n

    def manages(self, place) -> bool:
        """Whether this person may take it away, or change who sees it."""
        if not place.family_id:
            return place.user_id == self.user.pk
        return GroupMember.objects.filter(group=place.family_id, user=self.user, manager=True).exists()

    def can_delete(self, place) -> bool:
        """Anyone who sees a place may tidy it away once it is empty."""
        return self.manages(place) or not (
            place.places.exists() or place.bundles.exists() or Item.objects.filter(place=place).exists()
        )


def move(place: Place, parent: Place | None, holder) -> None:
    """Puts a place, with all that is inside it, in another one or on its own. The caller saves it."""
    whose = parent.whose if parent else Place.held_by(holder)
    place.parent = parent
    if place.whose != whose:
        place.user, place.family = whose["user"], whose["family"]
        waiting = [place.pk] if place.pk else []
        while waiting:
            inside = Place.objects.filter(parent__in=waiting)
            waiting = list(inside.values_list("pk", flat=True))
            Place.objects.filter(pk__in=waiting).update(**whose)


def put(items, place: Place | None) -> int:
    """Puts things in a place, each with all that is in its box, and says how many. The caller asked can_put_in(), and
    is in a transaction."""
    if place and not held(Place.objects.filter(pk=place.pk)).first():
        raise Clash
    chosen = [item.pk for item in items]
    moved = Item.objects.filter(Q(pk__in=chosen) | Q(box__in=chosen))
    moved.update(place=place, changed_at=timezone.now())
    return len(chosen)


def take_away(place: Place) -> dict[str, list[int]]:
    """Deletes a place. What was in it is then in the one around it, or nowhere. The caller holds the places. Returns
    the numbers of all that it moved, for putting it back: see place_undoing.py."""
    # Someone may be putting a thing in a box that stands here, which can't be seen until they are done. Moving the
    # box waits for them. After that nobody can add anything, and the second time finds what they put here.
    first = _empty(place)
    list(held(Place.objects.filter(pk=place.pk), leaving=True))
    later = _empty(place)
    place.delete()
    return {name: [*first[name], *later[name]] for name in first}


def _empty(place: Place) -> dict[str, list[int]]:
    """Moves all that is directly in a place to the one around it."""
    here = Item._base_manager.filter(place=place)  # also copies that are counted with others, which may come back
    moved = {
        # Always in this order, so that two don't wait for each other.
        "things": list(held(here.order_by("pk")).values_list("pk", flat=True)),
        "inside": list(place.places.order_by("pk").values_list("pk", flat=True)),
        "bundles": list(place.bundles.order_by("pk").values_list("pk", flat=True)),
    }
    here.update(place=place.parent)
    place.places.update(parent=place.parent)
    place.bundles.update(place=place.parent)
    return moved
