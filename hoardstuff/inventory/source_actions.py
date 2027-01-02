"""What someone can do with what the sources say about a thing: ask them again, go by their word instead of one's own,
and say which other things it is an edition of."""

from django.http import Http404
from django.utils.translation import gettext as _

from hoardstuff import lookup
from hoardstuff.actions import Did, Refused
from hoardstuff.importing import filling
from hoardstuff.importing.models import Unfilled

from . import details, history, values
from .access import open_item, open_to_change
from .models import Action
from .refresh import refresh as ask_again


def go_back(person, pk: int, paths: list[str]) -> Did:
    """Drops someone's own values for the source's."""
    thing = open_to_change(person, pk)
    with history.doing(person, Action.Kind.EDIT, thing) as done:
        details.go_back(thing, paths, by=person)
    source = lookup.source_name(thing.source) or _("the source")
    return Did(done, _("Now it's what %(source_name)s says.") % {"source_name": source}, thing)


def refresh(person, pk: int) -> Did:
    """Asks the source of a thing again. What someone filled in themselves stays."""
    thing = open_to_change(person, pk)
    if thing.source not in lookup.asked_again():
        raise Http404
    about = {"name": lookup.source_name(thing.source)}
    try:
        changed = ask_again(thing)
    except lookup.SourceError as exc:
        raise Refused(str(exc)) from None
    if changed:
        return Did(history.adopt(person, thing), _("Updated from %(name)s.") % about, thing)
    return Did(None, _("%(name)s has nothing new.") % about, thing)


def fill_in(person, pk: int) -> Did:
    """Tries again for the details that a thing still waits for."""
    thing = open_to_change(person, pk)
    waiting = Unfilled.objects.select_related("user").filter(item=thing).first()
    if waiting and (problem := filling.look_up(waiting, thing)):
        raise Refused(
            str(problem) if isinstance(problem, lookup.SourceError) else _("That didn't work. Try again later.")
        )
    return Did(None, _("Its cover and details are here."), thing)


def leave_out(person, pk: int) -> Did:
    """Stops trying to get them."""
    thing = open_to_change(person, pk)
    Unfilled.objects.filter(item=thing).delete()
    return Did(None, "", thing)


def ask_price(person, pk: int) -> Did:
    """Asks what it sells for now. Whether someone has a price that this person may know is beside it."""
    thing = open_to_change(person, pk)
    if not values.can_ask(thing, person):
        raise Http404
    try:
        found = values.ask(thing)
    except lookup.SourceError as exc:
        raise Refused(str(exc)) from None
    if found.amount is not None and found.found_at < found.asked_at:
        return Did(None, _("Nobody has a newer price for it."), thing, False)
    if found.amount is not None and found.holder in (None, person):
        says = _("%(source_name)s has a price for it.") % {"source_name": lookup.source_name(found.source)}
        return Did(None, says, thing, True)
    return Did(None, _("Nobody has a price for it."), thing, False)


def same_as(person, pk: int, other: int) -> Did:
    """Says that a thing is another edition of something."""
    thing, same = open_to_change(person, pk), open_item(person, other)
    if same.collection.type_id != thing.collection.type_id or not same.work_key:
        raise Http404
    with history.doing(person, Action.Kind.EDIT, thing, same) as done:
        thing.same_as = same.work_key
        if same.can_change(person) and not same.same_as:
            # So that they stay together when the other one's title changes.
            same.same_as = same.work_key
            same.save()
        thing.save()
    return Did(done, _("Now an edition of %(title)s.") % {"title": same.title}, thing)


def on_its_own(person, pk: int) -> Did:
    """Says that it isn't what it was taken for."""
    thing = open_to_change(person, pk)
    with history.doing(person, Action.Kind.EDIT, thing) as done:
        thing.same_as = f"apart|{thing.pk}"
        thing.save()
    return Did(done, _("It stands on its own now."), thing)
