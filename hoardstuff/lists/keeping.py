"""Putting things in lists. Whoever calls this has made sure that the person can see the things."""

from django.db.models import Q
from django.utils.translation import gettext as _

from hoardstuff import public_links
from hoardstuff.inventory.models import Item

from .models import FAVORITES, ListEntry, NamedList, ThingList
from .showing import Showing, may_open


def tidy(name: str) -> str:
    return " ".join(name.split())[: ThingList.LONGEST].strip()


def favorites_of(user) -> ThingList:
    return ThingList.objects.get_or_create(owner=user, favorites=True, defaults={"name": FAVORITES, "wall": "rose"})[0]


def _one_line(name: str) -> str:
    return " ".join(name.split())


def open_lists(user) -> list[ThingList]:
    """The lists this person can put things in, each with the `label` that picks it. Someone else's says whose it
    is, so that nobody shows a thing to others by typing a name that they thought was new."""
    lists = sorted(
        ThingList.objects.open_to(user).select_related("owner"),
        key=lambda one: (one.owner_id != user.pk, one.name.casefold(), one.pk),
    )
    taken = set()
    for one in lists:
        one.label = one.name
        if one.owner_id != user.pk:
            for owner in (str(one.owner), one.owner.username):
                one.label = _one_line(_("%(list)s (from %(owner)s)") % {"list": one, "owner": owner})
                if one.label.casefold() not in taken:
                    break
        taken.add(one.label.casefold())
    return lists


class Lists:
    """One person's lists, by name, however it is written. A name that isn't there yet starts a list. With *shared*,
    also the lists of others that they can add to, by their label."""

    def __init__(self, user, *, shared: bool = False):
        self.user = user
        if shared:
            self._known = {found.label.casefold(): found for found in open_lists(user)}
        else:
            self._known = {found.name.casefold(): found for found in ThingList.objects.filter(owner=user)}

    def named(self, name: str) -> ThingList | None:
        """The list with this name, or None when it isn't one."""
        if found := self._known.get(_one_line(name).casefold()):
            return found
        name = tidy(name)
        if not name:
            return None
        if (found := self._known.get(name.casefold())) is None:
            favorites = name.casefold() in ("favorites", "favourites")
            found = favorites_of(self.user) if favorites else ThingList.objects.create(owner=self.user, name=name)
            self._known[name.casefold()] = found
        return found


def put(found: ThingList, items, *, by=None) -> int:
    """Adds things, by number, and says how many weren't there yet. *by* is the list's owner if it isn't given."""
    items, by = dict.fromkeys(items), by or found.owner
    adder = None if by.pk == found.owner_id else by.pk
    there = dict(found.entries.values_list("item_id", "added_by_id"))
    new = [ListEntry(list=found, item_id=pk, added_by_id=adder) for pk in items if pk not in there]
    ListEntry.objects.bulk_create(new, batch_size=500, ignore_conflicts=True)
    if again := [pk for pk in items if pk in there and there[pk] != adder]:
        _vouch(found, again, by, adder)
    return len(new)


def _vouch(found: ThingList, items: list[int], by, adder: int | None) -> None:
    """For what someone else added already. It becomes this person's entry if that shows it to more people: they
    may show it to anyone and who added it may not, or it doesn't show at all any more."""
    showing = Showing(found, by)
    again = Item.objects.filter(pk__in=items)
    mine = set(again.filter(may_open(by, showing.shelves[by].values())).values_list("pk", flat=True))
    open_now = set(showing.open_to_all.filter(pk__in=items).values_list("pk", flat=True))
    seen = set(showing.items.filter(pk__in=items).values_list("pk", flat=True))
    better = [pk for pk in items if pk not in open_now and (pk in mine or pk not in seen)]
    found.entries.filter(item__in=better).update(added_by=adder)


def by_item(user, **narrowed) -> dict[int, list[ThingList]]:
    """The lists of this person that each thing is in, by the thing's number."""
    found = {}
    lists = {one.pk: one for one in ThingList.objects.filter(owner=user)}
    entries = ListEntry.objects.filter(list__owner=user, **narrowed).order_by()
    for item, number in entries.values_list("item_id", "list_id"):
        found.setdefault(item, []).append(lists[number])
    for mine in found.values():
        mine.sort(key=lambda one: (not one.favorites, one.name.casefold(), one.pk))
    return found


def removable(user, *items: Item):
    """The entries of these things that this person can take out: what is in their lists, and what they added to
    others' lists that they can still open."""
    return ListEntry.objects.standing().filter(Q(list__owner=user) | Q(added_by=user), item__in=items)


def seen_by(found: NamedList, user=None) -> str:
    """Says who else sees what was just added, since a list may have been shared long ago. *user* added it, or the
    list's owner if it isn't given."""
    who = [str(one) for one in found.shared_with if one != user]
    if user and found.owner_id != user.pk:
        who.insert(0, str(found.owner))
    if found.public_token and public_links.allowed():
        who.append(_("anyone with its public link"))
    return " " + _("It is shared with %(who)s.") % {"who": ", ".join(who)} if who else ""
