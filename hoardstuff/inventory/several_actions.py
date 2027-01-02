"""What someone can do with several things at once. several.py does the work, and asks for each thing what they may."""

from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from hoardstuff.actions import Did, Refused, checked
from hoardstuff.lists.keeping import Lists, put, seen_by

from . import history, removing, several
from .access import shelve
from .models import Action, Item
from .several_forms import NOTHING


def open_things(person, wanted: list[int]) -> list[Item]:
    """Those of them that this person sees."""
    if len(wanted) > several.MOST:
        raise Refused(_("That is more than %(most)s things. Narrow it down.") % {"most": several.MOST})
    if not (things := several.open_all(person, wanted)):
        raise Refused(_("Tick what to change."))
    return things


def _did(done, outcome: several.Outcome, says: str, things, **values) -> Did:
    """How many did, and why the rest didn't. The outcome is beside it."""
    if outcome.changed:
        return Did(done, f"{says % {'total': outcome.changed, **values}} {outcome.rest}".strip(), things, outcome)
    return Did(done, "", things, outcome, [f"{_('Nothing changed.')} {outcome.rest}".strip()])


def change(person, wanted: list[int], fill) -> Did:
    """*fill* makes a ChangeForm for the things."""
    things = open_things(person, wanted)
    form = checked(fill(things))
    changes, cleaned = form.changes(), form.cleaned_data
    named, out, status = cleaned.get("list_in", "").strip(), cleaned.get("list_out"), cleaned.get("status")
    if not (changes or named or out or status):
        raise Refused(_("Fill in what to change."))
    numbers, says, but, outcome = [thing.pk for thing in things], [], [], several.Outcome()
    with history.doing(person, Action.Kind.EDIT, *(things if changes else ())) as done:
        if changes:
            outcome = several.change(person, numbers, changes)
            text = ngettext("%(total)s thing changed.", "%(total)s things changed.", outcome.changed)
            did = _did(done, outcome, text, things)
            says += [did.says] if did.says else []
            but += did.but
        if named and (found := Lists(person, shared=True).named(named)):
            done.beside.watch_list(found, things)
            new = put(found, numbers, by=person)
            text = ngettext("%(new)s thing added to %(list)s.", "%(new)s things added to %(list)s.", new)
            says.append(text % {"new": new, "list": found} + seen_by(found, person))
        if out:
            done.beside.watch_list(form.there[out], things)
            gone = several.take_out(person, form.there[out], things)
            text = ngettext("%(total)s thing is out of %(list)s.", "%(total)s things are out of %(list)s.", gone)
            says.append(text % {"total": gone, "list": form.there[out]})
        if status:
            done.beside.watch_yours(things)
            noted = several.say_how_far(person, things, "" if status == NOTHING else status)
            text = ngettext(
                "How far you are is noted on %(total)s thing.", "How far you are is noted on %(total)s things.", noted
            )
            says.append(text % {"total": noted})
    return Did(done, " ".join(says), things, outcome, but)


def move(person, wanted: list[int], to: int) -> Did:
    """Moves them to another collection of the same type, with what goes along."""
    things = open_things(person, wanted)
    with history.doing(person, Action.Kind.MOVE, *things) as done:
        target, outcome = several.move(person, [thing.pk for thing in things], str(to))
    if target is None:
        raise Refused(_("Choose where to move them."))
    says = ngettext("%(total)s thing is in %(name)s now.", "%(total)s things are in %(name)s now.", outcome.changed)
    return _did(done, outcome, says, things, name=target.name)


def remove(person, wanted: list[int], fill) -> Did:
    """Puts them in the bin, or says that they were sold, given away or lost. *fill* makes a RemoveSeveralForm."""
    things = open_things(person, wanted)
    said = checked(fill()).cleaned_data
    with history.doing(person, Action.Kind.REMOVE, *things) as done:
        outcome = several.remove(person, [thing.pk for thing in things], said["why"], on=said["on"], to=said["to"])
    if said["why"] == removing.BIN:
        says = ngettext(
            "%(total)s thing is in the bin for %(days)s days.", "%(total)s things are in the bin for %(days)s days.",
            outcome.changed,
        )  # fmt: skip
        return _did(done, outcome, says, things, days=removing.KEPT.days)
    says = ngettext(
        "%(total)s thing is marked as %(gone)s.", "%(total)s things are marked as %(gone)s.", outcome.changed
    )
    return _did(done, outcome, says, things, gone=Item.Gone(said["why"]).label.lower())


def put_back(person, wanted: list[int], *, let_go: bool = False) -> Did:
    """Takes them out of the bin, or back after they were *let go*."""
    seen, back = removing.Removed(person), 0
    found = Item.everything.filter(pk__in=wanted[: several.MOST], collection__in=list(seen.shelves))
    things = shelve(found.select_related("owner"), seen.shelves)
    with history.doing(person, Action.Kind.BACK, *things) as done:
        for thing in things:
            there = thing.gone and not thing.binned_at if let_go else thing.binned_at
            if there and thing.can_change(person):
                removing.put_back(thing)
                back += 1
    if not back:
        raise Refused(_("Tick what to put back."))
    says = ngettext("%(total)s thing put back.", "%(total)s things put back.", back) % {"total": back}
    return Did(done, says, things)
