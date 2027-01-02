"""What someone can do with the codes on things and places. tags.py has the rules."""

from contextlib import contextmanager

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _

from hoardstuff.actions import Did, Refused

from . import copies, history, labels, several, tags
from .access import open_to_change
from .models import Action, Item, Place
from .place_actions import open_place


class Taken(Refused):
    """The code is on something else. *by* is what, if this person may take it off there."""

    def __init__(self, says: str, by=None):
        super().__init__(says)
        self.by = by


def open_holder(person, *, item: int = 0, place: int = 0):
    """The thing or the place, for someone who may put a code on it."""
    return open_to_change(person, item) if item else open_place(person, place)[1]


@contextmanager
def _changing(person, *holders):
    with history.doing(person, Action.Kind.TAGS) as done:
        history.watch_rows("tags", *(holder for holder in holders if isinstance(holder, Item)))
        done.beside.watch_places(*(holder for holder in holders if isinstance(holder, Place)))
        yield done


def _which(person, holder, one: bool):
    """What gets the code. A code names one copy, so of several that are counted together *one* is set apart for it,
    unless someone says that it is for all of them, such as for a bag of cards."""
    if isinstance(holder, Place) or not one:
        return holder
    shelf = holder.collection
    apart = copies.set_apart(holder, by=person)
    if apart is None:
        return holder
    apart.collection = shelf
    return apart


def put_on(person, holder, code: str, *, one: bool = False, instead: bool = False) -> Did:
    """Puts a code on a thing or a place. *instead* takes it off what it is on now. Gives what has it then."""
    try:
        with _changing(person, holder) as done:
            holder = _which(person, holder, one)
            code = tags.put_on(person, holder, code, instead=instead)
    except tags.Taken as exc:
        raise Taken(str(exc), exc.by if tags.can_take_off(person, exc.by, tags.read(code)) else None) from None
    except tags.BadTag as exc:
        raise Refused(str(exc)) from None
    return Did(done, _("%(code)s is on %(called)s now.") % {"code": code, "called": tags.called(holder)}, holder, code)


def make(person, holder, *, one: bool = False) -> Did:
    """Gives a thing a code from here, to print on a label. A place always has one."""
    with _changing(person, holder) as done:
        holder = _which(person, holder, one)
        code = holder.code if isinstance(holder, Place) else tags.label_of(holder)
    return Did(done, _("It has a code now."), holder, code)


def take_off(person, holder, tag: int) -> Did:
    gone = get_object_or_404(holder.tags, pk=tag)
    with _changing(person, holder) as done:
        gone.delete()
    return Did(done, _("%(code)s is off now.") % {"code": gone}, holder)


def label_all(person, items: list[int]) -> Did:
    """Gives each of these things a code from here, as many as fit in one go. They are beside it."""
    things = [thing for thing in several.open_all(person, items) if thing.can_change(person)]
    if not things:
        raise PermissionDenied
    done_with = things[: labels.MOST]
    with _changing(person, *done_with) as done:
        for thing in done_with:
            tags.label_of(thing)
    return Did(done, "", things, done_with)
