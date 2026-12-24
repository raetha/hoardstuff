"""How far someone is with many things at once, for search, statistics and picking one: what they haven't started,
and what they rated highly. Like everything in Personal, it is only ever about the person who asks."""

from collections import defaultdict

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.inventory import seasons
from hoardstuff.lookup.series import number_key
from hoardstuff.plugins import Status

from .models import WORDS, Personal

NEW = "new"  # not started, whether or not they said they want to
# What nobody says about a thing by itself, so it isn't in WORDS.
NEW_WORDS = {
    "books": gettext_lazy("Unread"),
    "comics": gettext_lazy("Unread"),
    "screen": gettext_lazy("Unwatched"),
    "boardgames": gettext_lazy("Unplayed"),
    "videogames": gettext_lazy("Unplayed"),
}


def words(shelves) -> dict[str, str]:
    """What to call each step for the things in these collections, such as "Unread". Words that fit all of them when
    they hold both books and films."""
    said = defaultdict(set)
    for lookup in {shelf.type.lookup for shelf in shelves} & WORDS.keys():
        for step, word in (WORDS[lookup] | {NEW: NEW_WORDS[lookup]}).items():
            said[step].add(str(word))
    fits_all = {
        NEW: _("Not started"),
        Status.WANTED.value: _("Planned"),
        Status.READING.value: _("Under way"),
        Status.READ.value: _("Finished"),
        Status.STOPPED.value: _("Gave up"),
    }
    if any(len(several) > 1 for several in said.values()):
        return fits_all
    return fits_all | {step: word for step, (word,) in said.items()}


def _done(status: str, times: int, reads: list) -> bool:
    """Whether they finished it once, also when they are at it again or want to be."""
    return status == Status.READ or times > 0 or any("finished" in read for read in reads)


def _part(item_data: dict, number: str) -> tuple:
    """Which part of a work something is: its number and its seasons."""
    return number_key(number), tuple(seasons.read(item_data))


def tell(user, items) -> None:
    """Gives each thing `far`, the steps it is at for this person, and `rated`, their rating out of 5 or None.

    Another edition or copy of what they finished counts as finished. So does what is in a box set that they
    finished. A box itself is only at a step when they said so, because what is in it has its own."""
    status, rated, finished, works = {}, {}, set(), defaultdict(set)
    known = Personal.objects.filter(user=user).values_list(
        "item_id", "status", "rating", "times", "reads", "item__collection__type_id", "item__work_key",
        "item__series_number", "item__data",
    )  # fmt: skip
    for pk, step, rating, times, reads, kind, work, number, data in known:
        status[pk], rated[pk] = step, rating
        if _done(step, times, reads):
            finished.add(pk)
            if work:
                works[kind, work].add(_part(data, number))
    for item in items:
        item.rated, item.far = rated.get(item.pk), ()
        if item.collection.type.lookup not in WORDS:
            continue
        step = status.get(item.pk, "")
        if step in (Status.READING, Status.STOPPED, Status.READ):
            item.far = (step,)
            continue
        if item.pk in finished or item.box_id in finished or _elsewhere(item, works):
            item.far = (Status.READ.value,)
        elif not item.inside:
            item.far = (NEW,)
        if step == Status.WANTED:
            item.far = (*(item.far or (NEW,)), Status.WANTED.value)


def _elsewhere(item, works) -> bool:
    """Whether they finished another edition of it: not another season, or another issue of the same comic."""
    parts = works.get((item.collection.type_id, item.work_key)) if item.work_key else None
    if not parts:
        return False
    mine = _part(item.data, item.series_number)
    return any(not any(a and b and a != b for a, b in zip(mine, part, strict=True)) for part in parts)
