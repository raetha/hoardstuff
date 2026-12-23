"""Putting things in lists. Whoever calls this has made sure that the person can see the things."""

from .models import FAVORITES, ListEntry, ThingList


def tidy(name: str) -> str:
    return " ".join(name.split())[: ThingList.LONGEST].strip()


def favorites_of(user) -> ThingList:
    return ThingList.objects.get_or_create(owner=user, favorites=True, defaults={"name": FAVORITES, "wall": "rose"})[0]


class Lists:
    """One person's lists, by name, however it is written. A name that isn't there yet starts a list."""

    def __init__(self, user):
        self.user = user
        self._known = {found.name.casefold(): found for found in ThingList.objects.filter(owner=user)}

    def named(self, name: str) -> ThingList | None:
        """The list with this name, or None when it isn't one."""
        name = tidy(name)
        if not name:
            return None
        if (found := self._known.get(name.casefold())) is None:
            favorites = name.casefold() in ("favorites", "favourites")
            found = favorites_of(self.user) if favorites else ThingList.objects.create(owner=self.user, name=name)
            self._known[name.casefold()] = found
        return found


def put(found: ThingList, items) -> int:
    """Adds things, by number, and says how many weren't there yet."""
    there = set(found.entries.values_list("item_id", flat=True))
    new = [ListEntry(list=found, item_id=pk) for pk in dict.fromkeys(items) if pk not in there]
    ListEntry.objects.bulk_create(new, batch_size=500, ignore_conflicts=True)
    return len(new)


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
