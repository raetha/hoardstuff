"""Putting things on wish lists, and into a collection once someone has them."""

from dataclasses import asdict, dataclass

from django.core.files.storage import default_storage
from django.db import transaction
from django.http import Http404
from django.utils import timezone

from hoardstuff.inventory import amazon, covers, details
from hoardstuff.inventory.models import Item
from hoardstuff.inventory.picture_views import send
from hoardstuff.lists.keeping import tidy

from . import arriving, pages, prices
from .models import Wish, WishLink, WishList


def named(user, name: str) -> WishList | None:
    """Someone's wish list with this name, however it is written. A name that isn't there yet starts one."""
    if not (name := tidy(name)):
        return None
    known = {one.name.casefold(): one for one in WishList.objects.filter(owner=user)}
    return known.get(name.casefold()) or WishList.objects.create(owner=user, name=name, wall="moss")


def put(found: WishList, kind, records) -> int:
    """Adds what someone wanted according to another program, except what is on the list. Says how many."""
    there = {(title.casefold(), maker.casefold()) for title, maker in found.wishes.values_list("title", "maker")}
    new = []
    for record in records:
        title, maker = record.title.strip()[:300], record.maker.strip()[:300]
        if (key := (title.casefold(), maker.casefold())) in there:
            continue
        there.add(key)
        year = record.year if record.year and 0 < record.year < 3000 else None
        new.append(Wish(list=found, type=kind, title=title, maker=maker, year=year, identifier=record.identifier[:60]))
    Wish.objects.bulk_create(new, batch_size=500)
    return len(new)


def from_lookup(found: WishList, kind, candidate) -> Wish:
    """A thing that a search found. Its picture and last details come after the page has answered."""
    wish = Wish(
        list=found, type=kind, title=candidate.called[:300], maker=candidate.maker[:300], year=candidate.year,
        identifier=candidate.identifier[:60], found=asdict(candidate),
    )  # fmt: skip
    arriving.expect(wish)
    wish.save()
    arriving.soon(wish)
    return wish


@dataclass
class Shown:
    """What a shop's page says, before anything of it is saved: a shop can take long to answer."""

    link: WishLink
    page: pages.Page | None
    picture: object = None


def look_at(url: str, price=None, *, picture: bool = True) -> Shown:
    """Asks the page for what it sells. A *price* that is given stays."""
    link = WishLink(url=url, price=price, priced_at=timezone.now() if price is not None else None)
    page = prices.look(link)
    fetched = covers.fetch([page.picture]) if picture and page and page.picture else None
    return Shown(link, page, fetched and fetched[1])


@transaction.atomic
def from_page(found: WishList, shown: Shown) -> Wish | None:
    """What a shop's page sells, or None when the page doesn't say."""
    page = shown.page
    if not page or not page.title:
        return None
    wish = Wish(list=found, title=page.title, maker=page.maker, identifier=page.identifier)
    if shown.picture:
        wish.show(shown.picture)
    wish.save()
    shown.link.wish = wish
    shown.link.save()
    return wish


@transaction.atomic
def link(wish: Wish, shown: Shown) -> WishLink:
    """Adds where to buy it, and its picture from there when it has none."""
    shown.link.wish = wish
    shown.link.save()
    if shown.picture and not wish.cover:
        wish.show(shown.picture)
        wish.save(update_fields=["cover", "cover_color"])
    return shown.link


@transaction.atomic
def into(shelf, wish: Wish, person) -> Item:
    """Makes a wish a thing in this collection, with all that is known about it."""
    item = Item(collection=shelf, added_by=person, copies=wish.count, acquired_on=timezone.localdate())
    if not shelf.joint and shelf.owner_id != person.pk:
        item.owner = person
    if wish.candidate:
        details.take(item, wish.candidate)
    before = details.snapshot(item)
    # Their own words for it win over the source's, as if they had typed them in the thing's form.
    same_name = wish.candidate and wish.title == wish.candidate.called[:300]  # which says the season as well
    for path in ("title", "maker", "year", "identifier")[1 if same_name else 0 :]:
        details.write(item, path, getattr(wish, path) or None)
    if page := next(filter(None, (amazon.parse(link.url) for link in wish.links.all())), ""):
        details.write(item, "amazon", page)
    details.save(item, before, by=person)
    if wish.cover:
        _bring_cover(item, wish, person)
    return item


def _bring_cover(item: Item, wish: Wish, person) -> None:
    try:
        with default_storage.open(covers.path(wish.cover)) as stored:
            picture = covers.read(stored.read())
    except (FileNotFoundError, covers.BadPicture):  # fmt: skip
        return
    covers.choose(item, covers.add(item, picture, by=person))
    item.save()


def cover_of(wish: Wish, name: str):
    """The file with this name, for someone who sees the wish."""
    stem = wish.cover.removesuffix(".jpg")
    sizes = {f"{stem}{size}.jpg": size for size in ("", "-m", "-s")} if stem else {}
    if name not in sizes:
        raise Http404
    return send(wish.cover, sizes[name])
