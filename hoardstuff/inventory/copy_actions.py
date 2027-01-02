"""What someone can do with the copies of a thing: count more, take one apart, count two together, and put some in
another place."""

from dataclasses import dataclass

from django.http import Http404
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from hoardstuff.actions import Did, Refused
from hoardstuff.together import Clash

from . import copies, history, photo_views, values, whereabouts
from .access import open_to_change
from .models import Action, Item
from .places import Places


@dataclass
class Added:
    """What is beside a Did of something that was added: each thing with how many of it are new."""

    piles: list[tuple[Item, int]]
    counted: bool = False  # whether that was only counted with copies that were there


def one_more(person, pk: int, many: int = 1, *, photo=None) -> Did:
    """Counts one more copy that is just like this one, or several. With a *photo* of one of them, that is a copy of its
    own. What was added is beside it."""
    thing = open_to_change(person, pk)
    if thing.box_id:
        raise Http404
    if photo or copies.has_own_photo(thing):
        return _beside(person, thing, many, photo)
    with history.doing(person, Action.Kind.ADD, thing) as done:
        before = thing.copies
        copies.count_more(thing, many)
    says = _("That makes %(copies)s copies of %(title)s.") % {"copies": thing.copies, "title": thing.called}
    return Did(done, says, thing, Added([(thing, thing.copies - before)], counted=True))


def _beside(person, thing: Item, many: int, photo) -> Did:
    """One more copy, or several, where a photo says which is which: the one in the *photo* that was taken while
    scanning is a copy of its own, and nothing is counted with a copy that has a photo."""

    def new(count: int) -> Item:
        item = Item(collection=thing.collection, added_by=person, owner=thing.owner, place=thing.place)
        copies.start_like(item, thing, by=person)
        item.copies = count
        item.save()
        history.made(item)
        copies.copy_cover(item, thing)
        values.soon(item)
        return item

    piles = []
    with history.doing(person, Action.Kind.ADD, thing) as done:
        rest = many
        if photo:
            item, rest = new(1), many - 1
            photo_views.keep(item, photo, by=person, caption=_("The front"))
            piles.append((item, 1))
        if rest:
            pile = thing
            if copies.has_own_photo(thing):
                pile = copies.alike(thing, rest, thing.place, by=person, noted=False)
            if pile:
                copies.count_more(pile, rest)
            else:
                pile = new(rest)
            piles.append((pile, rest))
    return Did(done, says_added(piles[0][0], many), piles[0][0], Added(piles))


def says_added(item: Item, many: int) -> str:
    says = _("%(copies)s copies of %(called)s added.") if many > 1 else _("%(called)s added.")
    return says % {"copies": many, "called": item.called}


def apart(person, pk: int) -> Did:
    """Takes one out of several copies, to say how that one differs. Gives that one."""
    thing = open_to_change(person, pk)
    with history.doing(person, Action.Kind.APART, thing) as done:
        found = copies.set_apart(thing, by=person)
    if found is None:
        raise Refused(_("There is only one copy."))
    found.collection = thing.collection
    return Did(done, _("This copy stands on its own now. Say how it differs from the rest."), found)


def join(person, pk: int, other: int) -> Did:
    """Counts another copy together with this one. That can't be undone: they can be set apart again, but nobody can
    tell what was whose."""
    thing, other = open_to_change(person, pk), open_to_change(person, other)
    if not copies.can_join(thing, other, person):
        raise Http404
    with history.doing(person, Action.Kind.JOIN, thing, other) as done:
        done.final = True
        if not copies.can_join(thing, other, person):
            raise Clash
        differ = copies.join(thing, other, by=person)
    if differ:
        says = _("These two differ, so they stay apart: %(what)s. Make that the same on both first.")
        raise Refused(says % {"what": ", ".join(differ)})
    thing.refresh_from_db(fields=["copies"])
    says = _("That makes %(copies)s copies of %(title)s.") % {"copies": thing.copies, "title": thing.title}
    return Did(done, says, thing)


def spread(person, pk: int, many: int, to: int | None) -> Did:
    """Puts some copies in another place, or in none, out of the ones that are together somewhere. Gives the thing that
    those are now."""
    pile, seen = open_to_change(person, pk), Places(person)
    place = seen.get(to) if to else None
    seen.tell(pile)
    whereabouts.tell(person, [pile])
    if not whereabouts.movable(person, [pile], seen) or (to and not place):
        raise Http404
    many = min(many, pile.free)
    if pile.place_id == (place and place.pk):
        raise Refused(_("They are there already."))
    with history.doing(person, Action.Kind.PLACE, pile) as done:
        moved = whereabouts.move(pile, many, place, by=person)
    return Did(done, ngettext("%(many)s copy moved.", "%(many)s copies moved.", many) % {"many": many}, moved)
