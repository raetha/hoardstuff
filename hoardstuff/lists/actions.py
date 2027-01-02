"""What people do with lists. What someone may see of one is said in showing.py."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from hoardstuff.actions import Did, Refused, checked
from hoardstuff.inventory import history
from hoardstuff.inventory.access import open_item, shelves_of
from hoardstuff.inventory.models import Action, Item
from hoardstuff.together import held

from .keeping import favorites_of, put, removable, seen_by
from .models import ThingList
from .showing import Showing


def open_list(person, pk: int) -> ThingList:
    """The list, if this person made it or was given it. Others are told it doesn't exist."""
    lists = ThingList.objects.visible_to(person).select_related("owner").prefetch_related("memberships__user")
    return get_object_or_404(lists.prefetch_related("memberships__group__people__user"), pk=pk)


def open_own(person, pk: int) -> ThingList:
    found = open_list(person, pk)
    if found.owner_id != person.pk:
        raise PermissionDenied
    return found


def open_to_add(person, pk: int) -> ThingList:
    """One that they can put things in."""
    found = open_list(person, pk)
    if not ThingList.objects.open_to(person).filter(pk=pk).exists():
        raise PermissionDenied
    return found


# ---- the list


def start(person, fill) -> Did:
    """*fill* makes a ListForm for a new list."""
    found = checked(fill(ThingList(owner=person))).save()
    return Did(None, _("Saved."), found)


@transaction.atomic
def change(person, pk: int, fill) -> Did:
    """*fill* makes a ListForm for the list as it is now."""
    held(ThingList.objects.filter(pk=pk, owner=person)).first()
    found = checked(fill(open_own(person, pk))).save()
    return Did(None, _("Saved."), found)


def delete(person, pk: int) -> Did:
    found = open_own(person, pk)
    found.delete()
    says = _("%(list)s deleted. The things that were in it are still in their collections.") % {"list": found}
    return Did(None, says, found)


# ---- what is in it


def _put(person, found: ThingList, items: list[int]) -> tuple:
    with history.doing(person, Action.Kind.LISTS) as done:
        done.beside.watch_list(found, items)
        new = put(found, items, by=person)
    return done, new


def _only_some(thing: Item, person) -> str:
    """Says so when the list can't show this thing to everyone it is shared with."""
    if thing.collection.owner_id == person.pk or thing.can_move(person):
        return ""
    return " " + _("%(title)s isn't yours to show, so only people who can see it already will find it there.") % {
        "title": thing.title
    }


def add(person, pk: int, found: ThingList) -> Did:
    """Puts a thing in a list that they can add to. Anyone who sees the thing may: it changes nothing about it."""
    thing = open_item(person, pk)
    done, _new = _put(person, found, [thing.pk])
    others = seen_by(found, person)
    says = _("%(title)s is in %(list)s.") % {"title": thing.title, "list": found}
    return Did(done, says + (others and others + _only_some(thing, person)), thing, found)


def add_all(person, found: ThingList, items) -> Did:
    """Puts several things in a list that they can add to. *items* are their numbers, all of things they can see."""
    done, new = _put(person, found, items)
    says = ngettext("%(new)s thing added to %(list)s.", "%(new)s things added to %(list)s.", new)
    return Did(done, says % {"new": new, "list": found} + seen_by(found, person), found)


def add_numbers(person, pk: int, items: list[int]) -> Did:
    """The same for numbers that come from elsewhere."""
    found = open_to_add(person, pk)
    seen = Item.objects.filter(pk__in=items, collection__in=list(shelves_of(person))).values_list("pk", flat=True)
    if missing := sorted(set(items) - set(seen)):
        raise Refused(_("You can't see these: %(numbers)s.") % {"numbers": ", ".join(map(str, missing))})
    return add_all(person, found, items)


def _take_out(person, found: ThingList, thing: Item) -> Did:
    with history.doing(person, Action.Kind.LISTS) as done:
        done.beside.watch_list(found, [thing])
        found.entries.filter(item=thing).delete()
    return Did(done, _("%(title)s is out of %(list)s.") % {"title": thing.title, "list": found}, thing, found)


def take_out(person, pk: int, item: int) -> Did:
    """Takes a thing out, as the list shows it. Its owner can do that with everything they see in it."""
    found = open_list(person, pk)
    showing = Showing(found, person)
    if (thing := showing.get(item)) is None:
        raise Http404
    showing.tell_adders(thing)
    if not thing.can_take_out:
        raise PermissionDenied
    return _take_out(person, found, thing)


def drop(person, pk: int, number: int) -> Did:
    """Takes a thing that they can open out of their own list, or out of another if they added it there."""
    thing = open_item(person, pk)
    entry = get_object_or_404(removable(person, thing).select_related("list"), list=number)
    return _take_out(person, entry.list, thing)


def favorite(person, pk: int, on: bool) -> Did:
    """The heart on a thing."""
    if on:
        open_item(person, pk)  # first, so that nobody gets a list for nothing
        return add(person, pk, favorites_of(person))
    return _take_out(person, favorites_of(person), open_item(person, pk))
