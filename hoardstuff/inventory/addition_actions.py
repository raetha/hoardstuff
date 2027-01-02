"""What someone can say about what goes with what, such as an expansion with its game. additions.py does the work."""

from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from hoardstuff import lookup
from hoardstuff.actions import Did, Refused

from . import additions, history, several
from .access import open_to_change, shelve, shelves_of
from .models import Action, AdditionList, Item


def open_it(person, pk: int) -> Item:
    """A thing of a type where things can go with others."""
    thing = open_to_change(person, pk)
    if not thing.collection.type.additions:
        raise Http404
    return thing


def put_together(person, pk: int, others: list[int], *, base: bool) -> Did:
    """Says that others go with this one, when it is the *base*, or that it goes with them."""
    thing = open_it(person, pk)
    shelves = shelves_of(person, type=thing.collection.type_id)
    here = Item.objects.filter(collection__in=list(shelves)).select_related("owner")
    ticked = shelve(here.filter(pk__in=others[: several.MOST]), shelves)
    with history.doing(person, Action.Kind.EDIT) as done:
        joined = sum(_join(person, one, thing) if base else _join(person, thing, one) for one in ticked)
    if not joined:
        raise Refused(_("Tick what goes with it.") if base else _("Choose what it goes with."))
    says = ngettext("%(total)s thing put with it.", "%(total)s things put with it.", joined) % {"total": joined}
    return Did(done, says if base else _("Saved."), thing)


def _join(person, item: Item, base: Item) -> bool:
    if not item.can_change(person):
        return False
    with additions.by_hand(item):
        return additions.join(item, base)


def take_apart(person, pk: int, other: int, *, base: bool) -> Did:
    """Says that they don't go together. Of one that only someone else may change, nothing changes."""
    thing = open_it(person, pk)
    shelves = shelves_of(person, type=thing.collection.type_id)
    here = Item.objects.filter(collection__in=list(shelves)).select_related("owner")
    other = shelve([get_object_or_404(here, pk=other)], shelves)[0]
    item, of = (other, thing) if base else (thing, other)
    if not item.can_change(person):
        raise Refused(_("You can't change that one."))
    with history.doing(person, Action.Kind.EDIT, item) as done, additions.by_hand(item):
        additions.part(item, of)
    return Did(done, _("They're apart now."), thing)


def look_up(person, pk: int) -> Did:
    """Asks the sources what was made to go with a thing."""
    thing = open_it(person, pk)
    if not additions.can_ask(thing):
        raise Refused(_("No source is set up that can tell."))
    try:
        row = additions.look_up(thing)
    except lookup.SourceError as exc:
        raise Refused(str(exc)) from None
    if not row.members:
        raise Refused(_("No source lists anything that goes with it."))
    says = _("This is what %(source_name)s lists.") % {"source_name": lookup.source_name(row.source)}
    return Did(None, says, thing)


@transaction.atomic
def count(person, pk: int, *, off: bool | None = None, leave: str = "", again: str = "") -> Did:
    """Says what should count as missing: nothing (*off*), all but one (*leave*), or one after all (*again*)."""
    thing = open_it(person, pk)
    Item.objects.select_for_update().get(pk=pk)  # so that two people leaving things out don't undo each other
    row, _made = AdditionList.objects.get_or_create(item=thing)
    if off is not None:
        row.off = off
    elif leave:
        row.left_out = sorted({*row.left_out, leave} & {member.key for member in row.whole().members})
    elif again:
        row.left_out = [kept for kept in row.left_out if kept != again]
    row.save(update_fields=["off", "left_out"])
    return Did(None, _("Saved."), thing)
