"""What someone can do with a thing: add it, change it, move it, remove it, and add pictures to it. See
hoardstuff/actions.py for what these have in common."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _

from hoardstuff.actions import Did, Refused, checked
from hoardstuff.importing import filling
from hoardstuff.scans import waiting
from hoardstuff.together import Clash

from . import (
    additions,
    arrivals,
    boxes,
    card_photos,
    copies,
    copy_actions,
    covers,
    details,
    history,
    removing,
    tags,
    undoing,
    values,
    whereabouts,
)
from .access import move_to, open_item, open_to_change, targets_for
from .models import Action, Item
from .places import Places, put

# ---- adding and changing


def add(person, form, *, box=None, found=None, like=None, photo=None, cover=None, tag: str = "") -> Did:
    """Adds the thing that an ItemForm is about. *found* is what a source knows of it and *like* another copy of it,
    when it was filled in from one of those. *photo* is one of this very copy, *cover* a picture for when the form
    has none, and *tag* a code to put on it. The cover that it got is beside it."""
    item = form.instance
    before = details.snapshot(item)
    given = checked(form).cleaned_data.get("cover_file")
    did = Did(None, "", item)
    with history.doing(person, Action.Kind.ADD, *([box] if box else [])) as did.done:
        form.put()
        details.save(item, before, by=person)
        additions.find_listed(item)
        if tag:
            try:
                tags.put_on(person, item, tag)
            except tags.BadTag as exc:
                did.but.append(str(exc))
        if like and not box:
            boxes.copy_contents(item, like, by=person)
        if photo:
            card_photos.keep(item, photo, by=person, caption=_("The front"))
    if found:
        filling.complete_soon(item, found, by=person)
    elif like and not given:
        copies.copy_cover(item, like)
    if picture := given or cover:
        did.beside = covers.add(item, picture, by=person)
        covers.choose(item, did.beside)
        item.save()
    waiting.found_its_place(person, item)
    if not found:
        values.soon(item)
    did.says = _("%(called)s added.") % {"called": item.called}
    return did


def add_found(
    person, shelf, found, *, whose=None, place=None, box=None, finish: str = "", many: int = 1, there=None,
    photo=None, tag: str = "",
) -> Did:  # fmt: skip
    """Adds what a source found to a collection where they can add things. The rest of what the source knows comes
    later. *there* is a copy to count it with, if there is one (copies.counts_with). One in a *photo* is a copy of its
    own. What was added is beside it, as copy_actions.Added."""
    if there and not photo:
        return copy_actions.one_more(person, there.pk, many)
    many = 1 if box else many

    def new(count: int) -> Item:
        if box:
            item = boxes.start(box, by=person)
        else:
            item = Item(collection=shelf, added_by=person, owner=whose, place=place)
        arrivals.take_in(item, found, finish=finish, copies=item.copies if box else count)
        return item

    did = Did(None, "")
    with history.doing(person, Action.Kind.ADD, *([box] if box else [])) as did.done:
        # The one in the photo is a copy of its own. The rest are only counted, with those that are there already.
        made = [new(1 if photo else many)]
        piles = [(made[0], made[0].copies)]
        if photo:
            card_photos.keep(made[0], photo, by=person, caption=_("The front"))
        if photo and many > 1:
            if there:
                copies.count_more(there, many - 1)
            else:
                made.append(new(many - 1))
            piles.append((there or made[-1], many - 1))
        if tag:
            try:
                tags.put_on(person, made[0], tag)
            except tags.BadTag as exc:
                did.but.append(str(exc))
    for item in made:
        filling.complete_soon(item, found, by=person)
        waiting.found_its_place(person, item)
    did.says = copy_actions.says_added(made[0], many)
    did.thing, did.beside = made[0], copy_actions.Added(piles)
    return did


def edit(person, pk: int, fill, *, uncover: bool = False) -> Did:
    """Changes what an ItemForm says. With *uncover* its cover goes. A new one is beside it."""
    photo = None
    open_to_change(person, pk)  # before anything is held for someone who may not
    with history.doing(person, Action.Kind.EDIT, pk) as done:
        thing = open_to_change(person, pk)
        before = details.snapshot(thing)
        form = checked(fill(thing))
        form.put()
        if picture := form.cleaned_data.get("cover_file"):
            photo = covers.add(thing, picture, by=person)
            covers.choose(thing, photo)
        elif uncover and (shown := thing.pictures.filter(name=thing.cover).first()):
            covers.drop(thing, shown)
        details.save(thing, before, by=person)
    values.soon(thing)  # another grade or finish has another price
    return Did(done, _("Saved."), thing, photo)


def move(person, pk: int, to: int, *, along: bool = False) -> Did:
    """Moves it to another collection of the same type. With *along*, so does what goes with it."""
    thing = open_item(person, pk)
    if not thing.can_move(person):
        raise PermissionDenied
    target = next((shelf for shelf in targets_for(person, thing) if shelf.pk == to), None)
    if target is None:
        raise Refused(_("Choose where to move it."))
    more = additions.that_go_along(thing, person) if along else []
    with history.doing(person, Action.Kind.MOVE, thing) as done:
        for one in [thing, *(one for one in more if one.can_move(person))]:
            move_to(one, target, by=person)
    return Did(done, _("%(title)s is in %(name)s now.") % {"title": thing.title, "name": target.name}, thing)


def put_in(person, pk: int, to: int, many: int | None = None) -> Did:
    """Says that a thing is in a place now. In a family that isn't only for its owner to say. With *many*, that many of
    its copies go there, to those that are there already, and only who may change it can split them. Gives what is
    there now, and where it was is beside it."""
    thing, seen = open_item(person, pk), Places(person)
    if thing.box_id or not seen.can_tell(thing):
        raise PermissionDenied
    if not (place := seen.get(to)):
        raise Http404
    if not seen.can_put_in(thing, place):
        raise PermissionDenied
    about = {"called": thing.called, "place": place}
    if thing.place_id == place.pk:
        raise Refused(_("%(called)s is in %(place)s already.") % about)
    with history.doing(person, Action.Kind.PLACE, thing) as done:
        if thing.box_id or not seen.can_put_in(thing, place):  # as it is now
            raise Clash
        seen.tell(thing)
        was, shelf = thing.where, thing.collection
        if many is None:
            put([thing], place)
        else:
            many = many if seen.can_put(thing) and many > 0 else thing.copies
            thing = whereabouts.move(thing, many, place, by=person)
            thing.collection = shelf
    if was:
        says = _("%(called)s is in %(place)s now. It was in %(was)s.") % (about | {"was": was.path})
    else:
        says = _("%(called)s is in %(place)s now.") % about
    return Did(done, says, thing, was)


# ---- removing


def to_remove(person, pk: int) -> Item:
    """A thing that this person may take off its shelf, or that was let go already, to change what was said of that."""
    if Item.objects.filter(pk=pk).exists():
        return open_to_change(person, pk)
    thing = removing.open_removed(person, pk)
    if thing.binned_at:
        raise Http404
    if not thing.can_change(person):
        raise PermissionDenied
    return thing


def remove(person, pk: int, fill) -> Did:
    """Puts it in the bin, or marks it as sold, given away or lost, as a RemoveForm says. Gives what was removed, which
    is a thing of its own when some copies stay."""
    thing = to_remove(person, pk)
    with history.doing(person, Action.Kind.REMOVE, thing) as done:
        gone = checked(fill(thing)).save(by=person)
    if gone.binned_at:
        says = _("%(called)s is in the bin for %(days)s days.") % {"called": gone.called, "days": removing.KEPT.days}
    else:
        how = gone.get_gone_display().lower()
        says = _("%(called)s is marked as %(gone)s.") % {"called": gone.called, "gone": how}
    return Did(done, says, gone)


def put_back(person, pk: int) -> Did:
    """Out of the bin, or back from having been let go."""
    thing = removing.open_removed(person, pk)
    if not thing.can_change(person):
        raise PermissionDenied
    with history.doing(person, Action.Kind.BACK, thing) as done:
        removing.put_back(thing)
    if thing.gone:
        says = _("%(called)s is out of the bin, and still marked as %(gone)s.")
        says %= {"called": thing.called, "gone": thing.get_gone_display().lower()}
    else:
        says = _("%(called)s is back in %(collection)s.") % {"called": thing.called, "collection": thing.collection}
    return Did(done, says, thing)


def delete(person, pk: int) -> Did:
    """For good, and only from the bin."""
    thing = removing.open_removed(person, pk)
    if not removing.may_delete(thing, person):
        raise PermissionDenied
    with transaction.atomic():
        history.hold(thing)  # nobody put it back just now
        thing.delete()
    return Did(None, _("%(called)s is deleted for good.") % {"called": thing.called}, thing)


# ---- pictures


def add_picture(person, pk: int, fill, *, as_cover: bool = False) -> Did:
    """Adds the picture of a PictureForm, which is the cover when there is none yet. It is beside the thing."""
    open_to_change(person, pk)
    with history.doing(person, Action.Kind.PICTURE, pk) as done:
        thing = open_to_change(person, pk)
        if thing.pictures.count() >= covers.MOST:
            says = _("A thing can have up to %(most)s pictures. Remove one first.")
            raise Refused(says % {"most": covers.MOST})
        given = checked(fill(thing)).cleaned_data
        picture = covers.add(thing, given["picture"], by=person, caption=given["caption"])
        history.note(thing, "picture", None, picture.name)
        if as_cover or not thing.cover:
            with details.changing(thing, by=person):
                covers.choose(thing, picture)
    return Did(done, _("Picture added."), thing, picture)


def _with_picture(person, pk: int, picture: int | str, change):
    open_to_change(person, pk)
    with history.doing(person, Action.Kind.PICTURE, pk) as done:
        thing = open_to_change(person, pk)
        which = {"name": picture} if isinstance(picture, str) else {"pk": picture}
        chosen = get_object_or_404(thing.pictures, **which)
        with details.changing(thing, by=person):
            change(thing, chosen)
    return done, thing, chosen


def choose_cover(person, pk: int, picture: int | str) -> Did:
    """Makes one of its pictures the cover. A picture is meant by its number or its name."""
    done, thing, chosen = _with_picture(person, pk, picture, covers.choose)
    return Did(done, _("That's the cover now."), thing, chosen)


def remove_picture(person, pk: int, picture: int | str) -> Did:
    done, thing, chosen = _with_picture(person, pk, picture, covers.drop)
    return Did(done, _("Picture removed."), thing, chosen)


# ---- undoing


def undo(person, pk: int) -> Did:
    """Undoes something that was done, or does it again when it was undone. Says what stays as it is now."""
    action, _rows, _shelves = undoing.open_action(person, pk)
    if not action.can_undo:
        raise Refused(_("That can't be undone.") if action.final else _("That was undone already."))
    everything = list(action.changes.select_related("action"))
    outcome, done = undoing.undo(person, everything, action=action)
    says = undoing.says(outcome, done, len(everything) < 2 and len(undoing.beside(action)) < 2)
    if not outcome.changed:
        raise Refused(says)
    return Did(done, says)
