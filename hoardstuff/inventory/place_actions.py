"""What someone can do with the places they keep things in. Each waits for whoever else is changing those of the same
people."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.utils.translation import gettext as _

from hoardstuff.actions import Did, checked

from .models import Place
from .places import Places, take_away


def open_place(user, pk, *, change: bool = False) -> tuple[Places, Place]:
    places = Places(user, change=change)
    if found := places.get(pk):
        return places, found
    raise Http404


@transaction.atomic
def add(person, fill) -> Did:
    """Adds the place that a PlaceForm is about. *fill* gets the places that there are."""
    made = checked(fill(Places(person, change=True))).save()
    return Did(None, _("%(made)s added.") % {"made": made}, made)


@transaction.atomic
def edit(person, pk: int, fill) -> Did:
    """*fill* gets the places that there are, and this one."""
    places, here = open_place(person, pk, change=True)
    checked(fill(places, here)).save()
    return Did(None, _("Saved."), here)


@transaction.atomic
def delete(person, pk: int) -> Did:
    """What was in it is then in the place around it, or nowhere."""
    places, here = open_place(person, pk, change=True)
    if not places.can_delete(here):
        raise PermissionDenied
    take_away(here)
    return Did(None, _("%(name)s deleted.") % {"name": here.name}, here)
