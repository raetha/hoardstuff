"""What people do with their wish lists. What others mark as a gift is in gifts.py."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _

from hoardstuff.actions import Did, Refused, checked
from hoardstuff.importing import filling
from hoardstuff.inventory import collecting, history, values
from hoardstuff.inventory.access import collections_of
from hoardstuff.inventory.models import ADDS, Action, CollectionType
from hoardstuff.lists.keeping import seen_by
from hoardstuff.together import held

from . import keeping, prices, undoing
from .models import Wish, WishLink, WishList


def open_list(person, pk: int) -> WishList:
    """The list, if this person made it or was given it. Others are told it doesn't exist."""
    lists = WishList.objects.visible_to(person).select_related("owner")
    return get_object_or_404(lists.prefetch_related("memberships__user", "memberships__group"), pk=pk)


def open_own(person, pk: int) -> WishList:
    found = open_list(person, pk)
    if found.owner_id != person.pk:
        raise PermissionDenied
    return found


def wish_of(found: WishList, pk: int) -> Wish:
    """A thing on a list."""
    wish = get_object_or_404(found.wishes.select_related("type"), pk=pk)
    wish.list = found
    return wish


def types_for(person) -> list[CollectionType]:
    """The types to offer: what someone collects first, then the others, since a wish can be the first."""
    mine = collecting.types_of(person)
    return mine + [kind for kind in collecting.offered_to(person) if kind not in mine]


def _changing(person, kind: str = Action.Kind.WISHES):
    """What is done to wishes in here can be undone, once it says which ones those are."""
    return history.doing(person, kind)


def _added(done, wish: Wish, found: WishList) -> Did:
    done.beside.made_wish(wish)
    return Did(done, _("%(wish)s is on %(list)s.") % {"wish": wish, "list": found} + seen_by(found), wish)


# ---- the list


def start(person, fill) -> Did:
    """*fill* makes a WishListForm for a new list."""
    found = checked(fill(WishList(owner=person, wall="moss"))).save()
    return Did(None, _("Saved."), found)


@transaction.atomic
def change(person, pk: int, fill) -> Did:
    """*fill* makes a WishListForm for the list as it is now."""
    held(WishList.objects.filter(pk=pk, owner=person)).first()
    found = checked(fill(open_own(person, pk))).save()
    return Did(None, _("Saved."), found)


def delete(person, pk: int) -> Did:
    found = open_own(person, pk)
    found.delete()
    return Did(None, _("%(list)s deleted.") % {"list": found}, found)


# ---- what is on it


def _save(form, picture, clear: bool) -> Wish:
    wish = form.save(commit=False)
    if "type" in form.changed_data:
        wish.found, wish.ask_at = {}, None  # what a source said about another kind of thing
    if picture:
        wish.show(picture)
    elif clear:
        wish.show(None)
    wish.save()
    return wish


def add(person, pk: int, fill, *, shown: keeping.Shown | None = None) -> Did:
    """*fill* makes a WishForm for a new wish, and gets the types to offer. *shown* is what the shop that it is at
    said, if that was asked already."""
    found = open_own(person, pk)
    form = checked(fill(Wish(list=found), types_for(person)))
    picture, url = form.cleaned_data["cover_file"], form.cleaned_data["url"]
    if url and not shown:
        shown = keeping.look_at(url, picture=not picture)
    with _changing(person) as done:
        wish = _save(form, picture, clear=False)
        if shown:
            keeping.link(wish, shown)
        did = _added(done, wish, found)
    return did


def edit(person, pk: int, wish: int, fill, *, clear: bool = False) -> Did:
    """*fill* makes a WishForm for the wish as it is now. *clear* takes its picture away."""
    found = open_own(person, pk)
    with _changing(person) as done:
        done.beside.watch_wishes(wish_of(found, wish))
        form = checked(fill(wish_of(found, wish), types_for(person)))
        thing = _save(form, form.cleaned_data["cover_file"], clear)
    return Did(done, _("Saved."), thing)


def add_found(person, pk: int, kind: CollectionType | None, candidate) -> Did:
    """Something that a search found."""
    found = open_own(person, pk)
    with _changing(person) as done:
        did = _added(done, keeping.from_lookup(found, kind, candidate), found)
    return did


def add_from_shop(person, pk: int, shown: keeping.Shown) -> Did:
    """What a shop's page sells, if it says so."""
    found = open_own(person, pk)
    with _changing(person) as done:
        if (wish := keeping.from_page(found, shown)) is None:
            raise Refused(
                _("That shop doesn't tell other programs what it sells. Fill it in, and the link stays."),
            )
        did = _added(done, wish, found)
    return did


def remove(person, pk: int, wish: int) -> Did:
    thing = wish_of(open_own(person, pk), wish)
    with _changing(person) as done:
        done.beside.watch_wishes(thing)
        undoing.drop(thing)
    return Did(done, _("%(thing)s removed.") % {"thing": thing}, thing)


def got(person, pk: int, wish: int, to: int | None = None) -> Did:
    """Takes a thing off the list because they have it now, and puts it in the collection *to* if that is given. What
    it is there comes back beside it."""
    thing, shelf = wish_of(open_own(person, pk), wish), None
    if to is not None:
        shelf = get_object_or_404(collections_of(person).filter(type=thing.type_id), pk=to)
        if shelf.role_of(person) not in ADDS:
            raise PermissionDenied
    with _changing(person, Action.Kind.ADD if shelf else Action.Kind.WISHES) as done:
        done.beside.watch_wishes(thing)
        # Asked twice, it still becomes one thing.
        if not Wish.objects.filter(pk=wish, got_at=None).update(got_at=timezone.now()):
            return Did(None, _("%(thing)s is off the list.") % {"thing": thing}, thing)
        item = keeping.into(shelf, thing, person) if shelf else None
        if item:
            history.made(item)
    if not item:
        return Did(done, _("%(thing)s is off the list.") % {"thing": thing}, thing)
    if thing.candidate and (thing.ask_at or thing.ask_tries):  # its picture hasn't come
        filling.complete_soon(item, thing.candidate, by=person)
    else:
        values.soon(item)
    says = _("%(thing)s is in %(collection)s now.") % {"thing": thing, "collection": item.collection}
    return Did(done, says, thing, item)


def not_got(person, pk: int, wish: int) -> Did:
    thing = wish_of(open_own(person, pk), wish)
    with _changing(person) as done:
        done.beside.watch_wishes(thing)
        thing.write(got_at=None)
    return Did(done, _("%(thing)s is on the list again.") % {"thing": thing}, thing)


# ---- where to buy it


def add_link(person, pk: int, wish: int, shown: keeping.Shown) -> Did:
    thing = wish_of(open_own(person, pk), wish)
    with _changing(person) as done:
        done.beside.watch_wishes(thing)
        made = keeping.link(thing, shown)
    return Did(done, _("The link to %(name)s is saved.") % {"name": made.name}, thing, made)


def _link(person, pk: int, wish: int, link: int) -> tuple[Wish, WishLink]:
    thing = wish_of(open_own(person, pk), wish)
    return thing, get_object_or_404(thing.links, pk=link)


def remove_link(person, pk: int, wish: int, link: int) -> Did:
    thing, gone = _link(person, pk, wish, link)
    with _changing(person) as done:
        done.beside.watch_wishes(thing)
        gone.delete()
    return Did(done, _("The link to %(name)s is gone.") % {"name": gone.name}, thing)


def ask_price(person, pk: int, wish: int, link: int) -> Did:
    """Asks a shop again what it wants for it."""
    thing, link = _link(person, pk, wish, link)
    page = prices.look(link)
    link.save()
    if not page or page.price is None:
        raise Refused(_("%(name)s doesn't tell other programs its price.") % {"name": link.name})
    return Did(None, _("%(name)s asks %(amount)s now.") % {"name": link.name, "amount": link.amount}, thing, link)
