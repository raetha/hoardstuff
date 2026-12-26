"""What comes from another service, taken for no more than it can be.

Any service can be broken into, and what it answers then isn't what a plugin expects. So everything a plugin gives
passes through here before anything is shown, kept or asked with it: a value of the wrong kind counts as missing, a
text is cut to what a detail can be, and an address has to be one on the web. docs/architecture.md, "What comes from
elsewhere", says what this is for."""

import json
import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from itertools import islice
from math import isfinite
from urllib.parse import urlsplit

LONGEST = 50_000  # letters of one text
NAME = 500  # letters of a title or a name. What is kept of it is shorter still: see details.tidy
LONGEST_ID = 80  # as Item.source_id
MOST_PARTS = 2_000_000  # values in one answer, since each takes far more memory than it has letters
MOST_FOUND = 500  # results of one search
MOST_LISTED = 2000  # values in one detail, such as the tracks of a box of records
MOST_WHOLE = 2**31 - 1
# What PostgreSQL can't keep, or no encoding can write.
_BROKEN = re.compile("[\0\ud800-\udfff]")
_CODE = re.compile(r"[A-Za-z0-9._:@/+-]+")
_DAY = re.compile(r"\d{4}(-\d\d(-\d\d)?)?", re.ASCII)


# ---- values


def refuse(text: str):
    raise ValueError(text)  # NaN and Infinity, which JSON doesn't have


def clean(value, longest: int | None = None):
    """What JSON gave, without signs that can't be saved, and with texts of at most *longest* letters."""
    if isinstance(value, str):
        return _BROKEN.sub("", value[:longest])
    if isinstance(value, list):
        return [clean(one, longest) for one in value]
    if isinstance(value, dict):
        return {clean(name, longest): clean(one, longest) for name, one in value.items()}
    if isinstance(value, int | float) and not abs(value) < 2**63:  # also what is no number at all
        return None
    return value


def loads(body: bytes | str):
    """The JSON that a service sent. ValueError when it can't be read, or is made to fill the memory."""
    signs = (b"{", b"[", b",") if isinstance(body, bytes) else ("{", "[", ",")
    if sum(body.count(sign) for sign in signs) > MOST_PARTS:
        raise ValueError("too many values")
    try:
        return clean(json.loads(body, parse_constant=refuse), LONGEST)
    except RecursionError as exc:
        raise ValueError("too many things inside each other") from exc


def text(value, longest: int = NAME) -> str:
    if isinstance(value, int | float) and not isinstance(value, bool):
        value = str(value)
    return _BROKEN.sub("", value[:longest]).strip() if isinstance(value, str) else ""


def whole(value, most: int = MOST_WHOLE, least: int = 0) -> int | None:
    """A whole number between these two."""
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal) or not isfinite(value):
        return None
    return int(value) if least <= value <= most else None


def year(value) -> int | None:
    return whole(value, 2999, 1)


def amount(value, most: Decimal = Decimal(10**8)) -> Decimal | None:
    if not isinstance(value, Decimal) or not value.is_finite():
        return None
    return value if 0 <= value < most else None


def day(value) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else None


def address(value, schemes: tuple[str, ...] = ("https", "http")) -> str:
    """A page or a picture on the web, and nothing else that a browser could open."""
    if not isinstance(value, str) or len(value) > 500 or re.search(r"[\s\0-\x1f\ud800-\udfff]", value):
        return ""
    try:
        parts = urlsplit(value)
    except ValueError:
        return ""
    return value if parts.scheme in schemes and parts.hostname else ""


def code(value) -> str:
    """A thing's number at another service, which goes into what that one is asked."""
    value = text(value, LONGEST_ID + 1)
    return value if len(value) <= LONGEST_ID and _CODE.fullmatch(value) and ".." not in value else ""


def details(found) -> dict:
    """The values of a thing's fields: texts, numbers, yes or no, and lists of texts."""
    if not isinstance(found, dict):
        return {}
    known = {}
    for key, value in islice(found.items(), 200):
        if isinstance(value, list | tuple | set):
            value = [one for part in islice(value, MOST_LISTED) if (one := text(part, 1000))]
        elif isinstance(value, str):
            value = clean(value, LONGEST)
        elif value is not None and not isinstance(value, bool):
            if not isinstance(value, int | float | Decimal) or not isfinite(value) or abs(value) >= 2**53:
                continue
        known[text(key)] = value
    return known


# ---- what plugins give. Each is put right in place, and given back.


def candidate(found):
    for name, longest in (
        ("title", NAME), ("maker", NAME), ("series", NAME), ("series_number", 40), ("identifier", 60),
        ("amazon", 2000), ("source_id", LONGEST_ID),
    ):  # fmt: skip
        setattr(found, name, text(getattr(found, name), longest))
    found.year, found.data = year(found.year), details(found.data)
    found.cover_url, found.cover_full = (address(url, ("https",)) for url in (found.cover_url, found.cover_full))
    found.source_url = address(found.source_url)
    found.exact, found.show, found.whole = (value is True for value in (found.exact, found.show, found.whole))
    platforms = found.platforms if isinstance(found.platforms, dict) else {}
    found.platforms = {text(name, 60): year(came) for name, came in islice(platforms.items(), 100) if text(name, 60)}
    finishes = found.finishes if isinstance(found.finishes, list) else []
    found.finishes = [name for one in finishes[:10] if (name := text(one, 60))]
    found.extends = [
        {"title": text(base.get("title"), 300), "source_id": text(base.get("source_id"), LONGEST_ID)}
        for base in islice(found.extends if isinstance(found.extends, list) else (), 50)
        if isinstance(base, dict)
    ]
    return found


def candidates(found, most: int = MOST_FOUND) -> list:
    """Those that have a title, since nothing can be shown or kept of one without."""
    return [one for one in map(candidate, islice(found or (), most)) if one.title]


def member(found):
    for name, longest in (("title", 300), ("maker", 300), ("part", 200), ("number", 40), ("source_id", LONGEST_ID)):
        setattr(found, name, text(getattr(found, name), longest))
    came = text(found.date, 10)
    found.date = came if _DAY.fullmatch(came) else came[:4] if _DAY.fullmatch(came[:4]) else ""
    found.cover_url, found.source_url = address(found.cover_url, ("https",)), address(found.source_url)
    found.announced, found.beside = found.announced is True, found.beside is True
    return found


def series(found):
    found.name, found.source_id = text(found.name, 300), text(found.source_id, LONGEST_ID)
    found.source_url = address(found.source_url)
    found.members = [member(one) for one in islice(found.members, 20_000)]
    return found


def seasons(found) -> dict[int, int | None]:
    """The seasons of a series, each with its year."""
    known = found.items() if isinstance(found, dict) else ()
    return {int(number): year(came) for number, came in islice(known, 200) if whole(number, 2999) is not None}


def watched(found) -> dict:
    """The seasons of a series, each with how much someone watched of it."""
    known = {}
    for number, season in islice((found or {}).items(), 1000):
        if whole(number, 2999) is None:
            continue
        season.episodes, season.seen = whole(season.episodes, 32767) or 0, whole(season.seen, 32767) or 0
        season.last = day(season.last)
        known[int(number)] = season
    return known


def folders(found) -> dict[str, str]:
    known = found.items() if isinstance(found, dict) else ()
    return {text(number, 40): text(name, 100) for number, name in islice(known, 1000) if text(number, 40)}


def worth(found):
    """None when it isn't a price that can be shown."""
    if not amount(found.amount) or not re.fullmatch("[A-Z]{3}", text(found.currency)):
        return None
    return type(found)(found.amount, found.currency, text(found.about, 200), address(found.url, ("https",)))


def worths(found, many: int) -> list:
    """What *many* things sell for. ValueError when it isn't about as many: nobody can tell then which is which."""
    found = list(islice(found, many + 1))
    if len(found) != many:
        refuse("another number of prices than of things")
    return [one and worth(one) for one in found]


def record(found):
    """One thing in a file or an account. What someone wrote themselves, such as a review, isn't cut."""
    for name, longest in (
        ("title", NAME), ("maker", NAME), ("series", NAME), ("series_number", 40), ("identifier", 60),
        ("amazon", 2000), ("kind", 40), ("key", NAME), ("box", NAME), ("group", 200), ("folder", 40),
        ("condition", 40), ("signed_by", 200), ("location", 1000), ("store", 200), ("currency", 3), ("gone", 40),
        ("gone_to", 200), ("notes", 2_000_000), ("review", 2_000_000), ("version", LONGEST), ("source_id", LONGEST_ID),
    ):  # fmt: skip
        setattr(found, name, text(getattr(found, name), longest))
    found.year, found.data = year(found.year), details(found.data)
    found.owned = found.owned if isinstance(found.owned, bool) else None
    found.show, found.signed = found.show is True, found.signed is True
    found.copies = max(1, whole(found.copies, 9999) or 1)
    found.read_count = whole(found.read_count, 32767) or 0
    found.pages_read, found.seconds_heard = whole(found.pages_read), whole(found.seconds_heard)
    for name in ("price", "value", "gone_for"):
        setattr(found, name, amount(getattr(found, name)))
    for name in ("acquired_on", "valued_on", "gone_on"):
        setattr(found, name, day(getattr(found, name)))
    found.rating = amount(found.rating, Decimal("5.01"))
    found.season_ratings = {
        number: stars for number, stars in islice(found.season_ratings.items(), 1000)
        if whole(number, 2999) is not None and amount(stars, Decimal("5.01"))
    }  # fmt: skip
    found.status = found.status if isinstance(found.status, StrEnum) else None
    found.reads = found.reads[:MOST_LISTED]
    for read in found.reads:
        read.started, read.finished = day(read.started), day(read.finished)
    found.tags = details({"tags": found.tags}).get("tags") if isinstance(found.tags, list) else []
    found.ids = {text(service, 30): number for service, given in found.ids.items() if (number := code(given))}
    return found
