"""Leaving what others share, with one's own things or without them.

What someone leaves behind keeps their name, and they can still take it along later. What is everyone's stays. "When
someone leaves" in docs/architecture.md has the rules, also for deleting an account, which is in accounts/leaving.py."""

from django import forms
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from hoardstuff.bundles import keeping as bundles

from . import collecting, private
from .models import HERE, Collection, Item, PersonalType, Place
from .wording import counted, said

NEW, STAY = "new", "stay"


def things_of(person, shelf: Collection):
    """Also what they removed, sold, gave away or lost, which only they and the managers know of."""
    return Item.everything.filter(collection=shelf, owner=person)


def groups_showing(shelf: Collection, person) -> list:
    """The groups through which someone sees a collection."""
    return [share.group for share in shelf.memberships.all() if share.group and person in dict(share.reach())]


def lost_without(group, person) -> list[Collection]:
    """What someone doesn't see any more once they leave a group."""
    shared = Collection.objects.filter(memberships__group=group).exclude(owner=person).with_people()
    return [
        shelf
        for shelf in shared
        if groups_showing(shelf, person) == [group] and person not in [share.user for share in shelf.memberships.all()]
    ]


def left_behind(person) -> list[Collection]:
    """The collections that hold things of theirs and that they can't see, each with `things`: how many."""
    held = set(Item.everything.filter(owner=person).order_by().values_list("collection_id", flat=True).distinct())
    held -= set(Collection.objects.visible_to(person).order_by().values_list("pk", flat=True))
    found = list(Collection.objects.filter(pk__in=held).select_related("type", "owner"))
    for shelf in found:
        shelf.things = counted(shelf.type, things_of(person, shelf).count())
    return found


class PartingForm(forms.Form):
    """Asks where someone's own things go, for each collection that has any."""

    def __init__(self, *args, person, shelves, may_stay=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.person, self.shelves = person, []
        types = {shelf.type_id for shelf in shelves}
        own = Collection.objects.filter(owner=person, type__in=types).with_people()
        self.own = {str(shelf.pk): shelf for shelf in own}
        for shelf in shelves:
            things = things_of(person, shelf)
            if total := things.count():
                self.shelves.append(shelf)
                self.fields[f"things-{shelf.pk}"] = self._field(shelf, total, things.filter(**HERE).count(), may_stay)

    def _field(self, shelf, total: int, here: int, may_stay: bool) -> forms.ChoiceField:
        to = {pk: one for pk, one in self.own.items() if one.type_id == shelf.type_id}
        removed = total - here
        about = {"things": counted(shelf.type, total), "name": shelf.name}
        return forms.ChoiceField(
            label=_("Where to put your %(things)s from %(name)s") % about,
            choices=[
                *((pk, self._called(one)) for pk, one in to.items()),
                (NEW, _("A new one for me, “%(name)s”") % {"name": said(shelf.type.name, shelf.type)}),
                *([(STAY, _("Stay there, with my name on them"))] if may_stay else []),
            ],
            # Nobody else gets to see them unless that is chosen.
            initial=next((pk for pk, one in to.items() if not (one.shared_with or one.public_token)), NEW),
            help_text=ngettext(
                "%(removed)s of them is in the bin, or was sold, given away or lost.",
                "%(removed)s of them are in the bin, or were sold, given away or lost.",
                removed,
            )
            % {"removed": removed}
            if removed
            else "",
        )

    @staticmethod
    def _called(shelf: Collection) -> str:
        about = {"name": shelf.name, "people": ", ".join(str(who) for who in shelf.shared_with)}
        if shelf.public_token:
            return _("%(name)s, which has a public link") % about
        if about["people"]:
            return _("%(name)s, shared with %(people)s") % about
        return shelf.name

    @transaction.atomic
    def take(self) -> str:
        """Moves what goes along, and says where it is now. Call it once they have left: a place that they only saw
        with their family doesn't come along."""
        made, told = {}, []
        for shelf in self.shelves:
            chosen = self.cleaned_data[f"things-{shelf.pk}"]
            if chosen == STAY:
                continue
            if chosen == NEW and shelf.type_id not in made:
                made[shelf.type_id] = _start(self.person, shelf.type)
            to = made[shelf.type_id] if chosen == NEW else self.own[chosen]
            count = _move(self.person, shelf, to)
            told.append(
                ngettext("%(things)s is in %(name)s now.", "%(things)s are in %(name)s now.", count)
                % {"things": counted(shelf.type, count), "name": to.name}
            )
        return " ".join(told)


def _start(person, kind) -> Collection:
    return Collection.objects.create(
        owner=person, type=kind, name=said(kind.name, kind), wall=collecting.next_wall(person)
    )


def _move(person, shelf: Collection, to: Collection) -> int:
    things = things_of(person, shelf)
    bring_fields(things, shelf, person)
    # A thing in the bin still names the box it was in, which may be someone else's by now. Putting it back would
    # take it to where that box is.
    things.filter(box__isnull=False).exclude(box__owner=person, box__collection=shelf).update(box=None)
    Item.everything.filter(box__owner=person, box__collection=shelf).exclude(owner=person).update(box=None)
    seen = list(Place.objects.visible_to(person).values_list("pk", flat=True))
    things.filter(place__isnull=False).exclude(place__in=seen).update(place=None)
    count = things.update(collection=to, changed_at=timezone.now())
    bundles.move_along(person, shelf, to)
    private.file_again(Collection.everything.filter(owner=person, type=to.type_id).select_related("type"))
    return count


def bring_fields(things, shelf: Collection, to) -> None:
    """Gives a person the fields that a collection's owner had added, as far as these things use them."""
    before = PersonalType.objects.filter(user=shelf.owner_id, type=shelf.type_id).first()
    filled = {key for data in things.values_list("data", flat=True) for key in data}
    brought = [field for field in (before.fields if before else []) if field["key"] in filled]
    if not brought:
        return
    personal, _made = PersonalType.objects.get_or_create(user=to, type=shelf.type)
    theirs = {field["key"]: field for field in personal.fields}
    for field in brought:
        kept = theirs.setdefault(field["key"], field)
        if field.get("private"):
            kept["private"] = True
    personal.fields = list(theirs.values())
    personal.save()
