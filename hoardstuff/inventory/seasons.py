"""Which seasons of a series a thing holds, and which are missing.

A set of discs is a thing, and its `seasons` field lists the numbers on it, 0 for the specials. How many seasons there
are is in `season_count`, which a source keeps up to date. What is missing is worked out from all the things of the
same series that belong to the same person."""

import re
from collections import defaultdict

from django.utils.translation import gettext as _
from django.utils.translation import ngettext

FIELD, COUNT = "seasons", "season_count"
HIGHEST = 2999  # some series number their seasons by year
MOST = 200
SPECIALS = "0"

_ORDINALS = (
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth "
    "fifteenth sixteenth seventeenth eighteenth nineteenth twentieth"
).split()
_CARDINALS = (
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty"
).split()
_WORDS = {word: number for words in (_ORDINALS, _CARDINALS) for number, word in enumerate(words, 1)}
_NUMBER = rf"(?:\d{{1,2}}|{'|'.join(_CARDINALS)})"
_ONE = re.compile(
    rf"\b(?:the )?(?:complete )?({'|'.join(_ORDINALS)}|\d{{1,2}}(?:st|nd|rd|th)) (?:season|series)\b", re.IGNORECASE
)
_SEVERAL = re.compile(
    rf"\b(?:the )?(?:complete )?(?:seasons?|series) ({_NUMBER}(?:\s*(?:-|–|to|&|and|,|\+)\s*{_NUMBER})*)\b",
    re.IGNORECASE,
)
_WHOLE = re.compile(r"\b(?:the )?complete (?:(?:tv|television) )?(?:series|seasons)\b", re.IGNORECASE)


class BadSeasons(ValueError):
    pass


def parse(value) -> list[str]:
    """The numbers in "1-3, 5" or a list of them, in order and each once. Raises BadSeasons for anything else."""
    parts = value if isinstance(value, list | tuple) else re.split(r"[,;&+]|\band\b", str(value).lower())
    found = set()
    for part in (str(part).strip().lower() for part in parts):
        if not part:
            continue
        if part == "specials":
            found.add(0)
            continue
        span = re.fullmatch(r"(?:seasons?|s)?\s*(\d{1,4})(?:\s*(?:-|–|to)\s*(\d{1,4}))?", part, re.ASCII)
        if not span:
            raise BadSeasons(part)
        low, high = int(span[1]), int(span[2] or span[1])
        if not low <= high <= HIGHEST or high - low >= MOST:
            raise BadSeasons(part)
        found.update(range(low, high + 1))
    if len(found) > MOST:
        raise BadSeasons("too many")
    return [str(number) for number in sorted(found)]


def shown(values) -> str:
    """ "1–3, 5 and specials"."""
    numbers = sorted(int(value) for value in values)
    spans = []
    for number in numbers:
        if not number:
            continue
        if spans and spans[-1][1] == number - 1:
            spans[-1][1] = number
        else:
            spans.append([number, number])
    text = ", ".join(str(low) if low == high else f"{low}–{high}" for low, high in spans)
    if 0 in numbers:
        text = _("%(text)s and specials") % {"text": text} if text else _("specials")
    return text


def named(values) -> str:
    """ "season 2", "seasons 1–3", "specials", or nothing."""
    if not values:
        return ""
    if set(values) == {SPECIALS}:
        return shown(values)
    return ngettext("season %(numbers)s", "seasons %(numbers)s", len(values)) % {"numbers": shown(values)}


def read(data: dict) -> list[str]:
    """The seasons in a thing's fields. Someone's own type can have a field of that name for something else."""
    value = data.get(FIELD)
    whole = isinstance(value, list) and all(isinstance(v, str) and v.isascii() and v.isdecimal() for v in value)
    return value if whole else []


def count(data: dict) -> int:
    number = data.get(COUNT)
    return int(number) if isinstance(number, int | float) and 0 < number <= MOST else 0


def missing(having, of: int) -> list[str]:
    """The ones up to the last that nobody has. Nothing where the numbers don't run from 1 to the count, since then
    nobody can tell which there are."""
    if not having or any(int(number) > of for number in having):
        return []
    return [str(number) for number in range(1, of + 1) if str(number) not in having]


def overview(item, others) -> dict | None:
    """What a thing's page says about its series. *others* are other things of the same work.

    `rows` has each season with the thing that holds it, None for a missing one."""
    here, total = read(item.data), max([count(thing.data) for thing in (item, *others)])
    if not here and not total:
        return None
    holds = {number: item for number in here}
    for other in others:
        if other.belongs_to == item.belongs_to:
            for number in read(other.data):
                holds.setdefault(number, other)
    gone = missing(holds, total)
    numbers = sorted({*holds, *gone}, key=int)
    return {
        "here": named(here), "elsewhere": any(holder != item for holder in holds.values()), "missing": named(gone),
        "total": total, "complete": bool(holds) and not gone and total >= max(map(int, holds)),
        "rows": [{"number": number, "holder": holds.get(number)} for number in numbers],
    }  # fmt: skip


def mark(items) -> None:
    """Notes on each thing whether seasons are missing from what its owner has of the series, among these things."""
    sets = defaultdict(list)
    for item in items:
        item.seasons_missing = False
        if read(item.data):
            whose = item.belongs_to
            sets[item.collection.type_id, item.work_key or item.pk, whose and whose.pk].append(item)
    for things in sets.values():
        having = {number for item in things for number in read(item.data)}
        gone = bool(missing(having, max(count(item.data) for item in things)))
        for item in things:
            item.seasons_missing = gone


def from_shop(title: str) -> tuple[str, list[str], bool]:
    """The title of a set without its seasons, which ones it names, and whether it says all of them."""
    if not (found := _in_title(title)) or not re.search(r"\w", title[: found[0].start()]):
        return title, [], False  # with no name before it, it is the name, as in "Series 7: The Contenders"
    said, numbers, whole = found
    before, after = title[: said.start()].rstrip(), title[said.end() :].lstrip()
    if before.endswith("("):
        after = after.removeprefix(")")
    left = f"{re.sub(r'[-:|,–( ]+$', '', before)} {after}"
    return re.sub(r"\s+", " ", left).strip(), numbers, whole


def _in_title(title: str) -> tuple | None:
    if whole := _WHOLE.search(title):
        return whole, [], True
    if one := _ONE.search(title):
        number = _WORDS.get(one[1].lower()) or int(re.sub(r"\D", "", one[1]))
        return one, [str(number)], False
    if several := _SEVERAL.search(title):
        text = re.sub(r"[a-z]+", lambda m: str(_WORDS.get(m[0], m[0])), several[1].lower())
        try:
            return several, parse(text), False
        except BadSeasons:
            pass
    return None
