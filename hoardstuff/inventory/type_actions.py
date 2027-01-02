"""What someone can do with types of their own, and with the fields that they add to other types."""

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _

from hoardstuff.actions import Did, Refused, checked

from .models import CollectionType, PersonalType


def open_type(person, pk: int) -> CollectionType:
    """One that this person may change."""
    kind = get_object_or_404(CollectionType, pk=pk)
    if not kind.can_edit(person):
        raise PermissionDenied
    return kind


def save(person, pk: int | None, fill) -> Did:
    """Makes a type, or changes the one with this number. *fill* makes a TypeForm for it."""
    kind = open_type(person, pk) if pk else CollectionType(created_by=person)
    checked(fill(kind)).save()
    return Did(None, _("%(name)s saved.") % {"name": kind.name}, kind)


def delete(person, pk: int) -> Did:
    kind = open_type(person, pk)
    if kind.collections(manager="everything").exists():
        says = _("%(name)s is used by a collection, perhaps one in the bin, so it can't be deleted.")
        raise Refused(says % {"name": kind.name})
    kind.delete()
    return Did(None, _("%(name)s deleted.") % {"name": kind.name}, kind)


def add_fields(person, pk: int, fill) -> Did:
    """Says which fields this person adds to a type, for their own collections. *fill* makes an OwnFieldsForm."""
    kind = get_object_or_404(CollectionType, pk=pk)
    checked(fill(theirs(person, kind))).save()
    return Did(None, _("Your fields are saved."), kind)


def theirs(person, kind: CollectionType) -> PersonalType:
    return PersonalType.objects.filter(user=person, type=kind).first() or PersonalType(user=person, type=kind)
