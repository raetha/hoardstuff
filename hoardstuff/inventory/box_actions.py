"""What someone can do with a box set: put things in it and take them out."""

from django.http import Http404
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from hoardstuff.actions import Did, Refused
from hoardstuff.importing.models import Unfilled

from . import boxes, history
from .access import open_to_change
from .models import Action, Item


def open_box(person, pk: int) -> Item:
    """A thing that others can go in."""
    box = open_to_change(person, pk)
    if box.box_id:
        raise Http404
    return box


def can_find(shelf) -> bool:
    """Whether a source can say what something in this collection is from its title."""
    return not shelf.type.by_hand and shelf.type.lookup != "barcode"


def put_in(person, pk: int, items: list[int]) -> Did:
    """Puts things in a box that are in the same collection. What can't go in stays where it is."""
    box = open_box(person, pk)
    things = list(box.collection.items.filter(pk__in=items))
    for thing in things:
        thing.collection = box.collection
    with history.doing(person, Action.Kind.BOX, box, *things) as done:
        put = boxes.fill(box, things, by=person)
    if not put:
        raise Refused(_("Tick what is in the box."))
    says = ngettext("%(total)s thing put in the box.", "%(total)s things put in the box.", put) % {"total": put}
    return Did(done, says, box)


def add_titles(person, pk: int, text: str) -> Did:
    """Adds a thing for each line. The sources are asked about them later."""
    box = open_box(person, pk)
    with history.doing(person, Action.Kind.ADD, box) as done:
        made = boxes.add_titles(box, text, by=person)
    if not made:
        raise Refused(_("Type a title that isn't in there yet."))
    if can_find(box.collection):
        Unfilled.objects.bulk_create([Unfilled(item=thing, user=person) for thing in made])
    says = ngettext("%(total)s thing added.", "%(total)s things added.", len(made)) % {"total": len(made)}
    return Did(done, says, box, made)


def take_out(person, pk: int) -> Did:
    """Takes one thing out of the box it is in. It stays in the collection."""
    thing = open_to_change(person, pk)
    with history.doing(person, Action.Kind.BOX, thing) as done:
        boxes.take_out(thing)
    return Did(done, _("%(called)s is out of the box now.") % {"called": thing.called}, thing)
