"""The keywords of things: what their pictures say, without what someone took away."""

from django.db import transaction
from django.db.models import Exists, OuterRef

from hoardstuff.inventory.models import Item, Picture
from hoardstuff.plugins import running

from . import on
from .models import Keywords, Look


def telling():
    """The pictures that keywords come from. A photo with the frame or the wall in it says less than the image alone,
    so it has no say where that is there too."""
    alone = Picture.objects.filter(item=OuterRef("item"), cut=Picture.Cut.IMAGE)
    return Picture.objects.exclude(Exists(alone), cut=Picture.Cut.AROUND)


def settle(items) -> None:
    """Brings the keywords of these things, by number, in line with their pictures. Only writes what changed."""
    found = {}
    looks = Look.objects.filter(picture__in=telling().filter(item__in=items)).order_by("picture_id")
    for item, words in looks.values_list("picture__item_id", "words"):
        found.setdefault(item, []).extend(words)
    with transaction.atomic():
        there = Item.everything.filter(pk__in=items).values_list("pk", flat=True)
        known = Keywords.objects.select_for_update().in_bulk(list(items))
        for item in there:
            row = known.get(item) or Keywords(item_id=item)
            words = Keywords.joined([word for word in dict.fromkeys(found.get(item, ())) if word not in row.dropped])
            if words != row.words:
                row.words = words
                row.save()


def drop(item, word: str) -> None:
    """Takes a keyword away, for good. Only someone can bring it back."""
    plugin = running.sight()
    # Without the plugin, an export that comes back still says what was taken away.
    if word in plugin.feature.words() if plugin else len(word) <= 60 and word.isprintable() and "|" not in word:
        _change(item, lambda dropped: [*dropped, word] if word not in dropped else dropped)


def bring_back(item, word: str) -> None:
    _change(item, lambda dropped: [one for one in dropped if one != word])


def _change(item, how) -> None:
    with transaction.atomic():
        Keywords.objects.get_or_create(item=item)
        row = Keywords.objects.select_for_update().get(item=item)
        row.dropped = how(row.dropped)
        row.save(update_fields=["dropped"])
        settle([item.pk])


def by_item(shelves) -> dict[int, tuple[str, ...]]:
    """The keywords of everything in these collections that has any."""
    if not on():
        return {}
    rows = Keywords.objects.filter(item__collection__in=shelves).exclude(words="")
    return {item: Keywords.split(text) for item, text in rows.values_list("item_id", "words")}
