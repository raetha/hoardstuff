"""What someone can do with a collection as a whole. Who it is shared with stays with its pages, since no program may
change that."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _

from hoardstuff.actions import Did, checked
from hoardstuff.together import held

from . import collecting, removing
from .access import open_collection
from .models import Collection


def start(person, fill) -> Did:
    """*fill* makes a CollectionForm for a new collection, and gets the types to offer."""
    form = checked(fill(Collection(owner=person), collecting.offered_to(person)))
    with transaction.atomic():
        shelf = form.save()
        form.share()
    return Did(None, _("%(name)s is ready.") % {"name": shelf.name}, shelf)


@transaction.atomic
def change(person, pk: int, fill) -> Did:
    """*fill* makes a CollectionForm for the collection as it is now."""
    held(Collection.objects.filter(pk=pk)).first()
    shelf = checked(fill(open_collection(person, pk, "owner"))).save()
    return Did(None, _("Saved."), shelf)


def put_in_bin(person, pk: int) -> Did:
    shelf = open_collection(person, pk, "owner")
    removing.put_in_bin(shelf, by=person)
    says = _("%(name)s is in the bin for %(days)s days.") % {"name": shelf.name, "days": removing.KEPT.days}
    return Did(None, says, shelf)


def _binned(person, pk: int) -> Collection:
    """Held, so that it can't be put back and deleted at once."""
    return get_object_or_404(held(Collection.everything.filter(owner=person, binned_at__isnull=False)), pk=pk)


@transaction.atomic
def put_back(person, pk: int) -> Did:
    shelf = _binned(person, pk)
    removing.put_back(shelf)
    return Did(None, _("%(shelf)s is back, and shared as it was.") % {"shelf": shelf}, shelf)


@transaction.atomic
def erase(person, pk: int) -> Did:
    """Deletes one that is in the bin, with all that is in it."""
    shelf = _binned(person, pk)
    shelf.delete()
    return Did(None, _("%(shelf)s is deleted for good.") % {"shelf": shelf}, shelf)
