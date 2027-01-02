"""What changed about things on wish lists, and undoing it. Only for whoever the list is of: history.Beside keeps it.

Nothing here reads a Gift. One that is marked stays with a wish that was removed, and shows again to the others when
that comes back. Its owner is told nothing of that, as everywhere."""

from decimal import Decimal

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from hoardstuff import extras
from hoardstuff.inventory import old_pictures
from hoardstuff.inventory.models import CollectionType
from hoardstuff.together import held

from .models import Wish, WishLink

# What someone fills in, and what came from a source with it.
COLUMNS = ("title", "maker", "year", "identifier", "note", "count", "most_wanted", "type_id", "found")
LINK = ("url", "shop", "price", "currency", "priced_at")
SHOPS = ("url", "shop")  # what says whether two links are the same: a price changes by itself


def states(numbers) -> dict[int, dict]:
    """What these wishes say now, by number. Nobody else changes them until the transaction is over."""
    found = {}
    for wish in held(Wish.everything.filter(pk__in=list(numbers)).order_by("pk")):
        said = {name: getattr(wish, name) for name in COLUMNS}
        said["cover"] = [wish.cover, wish.cover_color] if wish.cover else None
        said["got"] = wish.got_at and wish.got_at.isoformat()
        said["here"] = wish.dropped_at is None
        said["links"] = [_plain(link) for link in WishLink.objects.filter(wish=wish)]
        found[wish.pk] = said
    return found


def _plain(link: WishLink) -> dict:
    return {
        "url": link.url, "shop": link.shop, "price": None if link.price is None else str(link.price),
        "currency": link.currency, "priced_at": link.priced_at and link.priced_at.isoformat(),
    }  # fmt: skip


def _same(path: str, one, other) -> bool:
    if path == "links" and one is not None and other is not None:
        one, other = ([[link[name] for name in SHOPS] for link in links] for links in (one, other))
    return one == other


def changes(before: dict, after: dict) -> dict[str, dict]:
    """{wish: {path: [old, new]}}, with only `here` for one that is new."""
    found = {}
    for pk, old in before.items():
        if not (new := after.get(pk)):
            continue
        if old is None:
            found[str(pk)] = {"here": [False, True]}
        elif differ := {path: [old[path], new[path]] for path in old if not _same(path, old[path], new[path])}:
            found[str(pk)] = differ
    return found


def of(user, kept: dict) -> list[Wish]:
    """The wishes that a change was about, also those that were removed."""
    if not extras.is_on("wish-lists"):
        return []
    return list(Wish.everything.filter(pk__in=[int(pk) for pk in kept], list__owner=user).select_related("list"))


def drop(wish: Wish) -> None:
    """Takes it off its list. It can come back for as long as a picture can: see inventory/history.py."""
    wish.dropped_at = timezone.now()
    wish.save(update_fields=["dropped_at"])


def undo(user, kept: dict, outcome) -> set[int]:
    """Puts back what these changes were before, and says which wishes that changed. Why not goes in the outcome."""
    wishes, done = {wish.pk: wish for wish in of(user, kept)}, set()
    now = states(wishes)
    for number, values in kept.items():
        if not (wish := wishes.get(int(number))):
            if extras.is_on("wish-lists"):
                outcome.kept["wish"] += 1
            continue
        why = set()
        for path, (old, new) in values.items():
            is_now = now[wish.pk][path]
            if _same(path, is_now, old):
                continue
            if not _same(path, is_now, new):
                why.add("since")
            elif _put_back(wish, path, old):
                done.add(wish.pk)
            else:
                why.add("picture")
        wish.save()
        outcome.kept.update(why)
    return done


def _put_back(wish: Wish, path: str, old) -> bool:
    match path:
        case "here":
            wish.dropped_at = None if old else timezone.now()
        case "got":
            wish.got_at = old and parse_datetime(old)
        case "cover":
            if old and not old_pictures.take_back(old[0], person=wish.list.owner):
                return False
            if wish.cover:
                old_pictures.keep(wish.cover, person=wish.list.owner)
            wish.cover, wish.cover_color = old or ("", "")
        case "links":
            wish.links.all().delete()
            for link in old:
                said = {name: link[name] for name in LINK}
                said["price"] = said["price"] and Decimal(said["price"])
                said["priced_at"] = said["priced_at"] and parse_datetime(said["priced_at"])
                WishLink.objects.create(wish=wish, **said)
        case "type_id":
            wish.type_id = old if CollectionType.objects.filter(pk=old).exists() else None
        case _:
            setattr(wish, path, old)
    return True
