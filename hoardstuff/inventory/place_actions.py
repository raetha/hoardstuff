"""What someone can do with the places they keep things in. Each waits for whoever else is changing those of the same
people."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from hoardstuff.actions import Did, Refused, checked

from . import history
from .access import shelve, shelves_of
from .forms import PlaceForm
from .models import Action, Item, Place
from .places import Places, put, take_away


def open_place(user, pk, *, change: bool = False) -> tuple[Places, Place]:
    places = Places(user, change=change)
    if found := places.get(pk):
        return places, found
    raise Http404


@transaction.atomic
def add(person, fill) -> Did:
    """Adds the place that a PlaceForm is about. *fill* gets the places that there are."""
    form = checked(fill(Places(person, change=True)))
    with history.doing(person, Action.Kind.PLACES) as done:
        made = form.save()
        done.beside.made_place(made)
    return Did(done, _("%(made)s added.") % {"made": made}, made)


@transaction.atomic
def edit(person, pk: int, fill) -> Did:
    """*fill* gets the places that there are, and this one."""
    places, here = open_place(person, pk, change=True)
    form = checked(fill(places, here))
    with history.doing(person, Action.Kind.PLACES) as done:
        done.beside.watch_places(here)
        form.save()
    return Did(done, _("Saved."), here)


@transaction.atomic
def delete(person, pk: int) -> Did:
    """What was in it is then in the place around it, or nowhere."""
    places, here = open_place(person, pk, change=True)
    if not places.can_delete(here):
        raise PermissionDenied
    with history.doing(person, Action.Kind.PLACES) as done:
        done.beside.watch_places(here)
        done.beside.took_away(here.pk, take_away(here))
    return Did(done, _("%(name)s deleted.") % {"name": here.name}, here)


def put_inside(person, pk: int, around: int) -> Did:
    """Puts a place in another one, with all that is in it."""

    def fill(places, here) -> PlaceForm:
        holder = str(here.family_id) if here.family_id else "me"
        now = {"name": here.name, "note": here.note, "parent": around, "holder": holder}
        return PlaceForm(now, instance=here, seen=places)

    did = edit(person, pk, fill)
    about = {"moved": did.thing, "place": open_place(person, around)[1]}
    return Did(did.done, _("%(moved)s is in %(place)s now, with all that is in it.") % about, did.thing)


def fill_up(person, pk: int, wanted: list[int]) -> Did:
    """Puts these things in a place, as far as this person may say where each is."""
    places, here = open_place(person, pk)
    shelves = shelves_of(person)
    things = Item.objects.filter(pk__in=wanted, collection__in=list(shelves), box=None).select_related("owner")
    chosen = [thing for thing in shelve(things, shelves) if places.can_put_in(thing, here)]
    if not chosen:
        raise Refused(_("Tick what to put here."))
    with history.doing(person, Action.Kind.PLACE, *chosen) as done:
        put(chosen, here)
    says = ngettext("%(chosen)s thing put in %(path)s.", "%(chosen)s things put in %(path)s.", len(chosen))
    return Did(done, says % {"chosen": len(chosen), "path": here.path}, here)
