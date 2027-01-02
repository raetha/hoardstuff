"""What someone can do with the places they keep things in. Each waits for whoever else is changing those of the same
people."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.utils.translation import gettext as _

from hoardstuff.actions import Did, checked

from . import history
from .models import Action, Place
from .places import Places, take_away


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
