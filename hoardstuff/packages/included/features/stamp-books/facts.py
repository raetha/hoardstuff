"""What a stamp says it is, made the same however someone writes it."""

import re
from dataclasses import dataclass
from functools import lru_cache

from hoardstuff.plugins.features import Told, plain

LONGEST = 200  # letters of a title, or of a line, that are looked at

COUNTRIES = {
    "us": ("usa", "unitedstates", "unitedstatesofamerica", "america"),
    "uk": ("gb", "greatbritain", "unitedkingdom", "britain", "england"),
    "germany": ("deutschland", "federalrepublicofgermany"),
    "vaticancity": ("vatican", "vaticancitystate", "holysee"),
    "netherlands": ("thenetherlands", "holland"),
}
_COUNTRY = {other: name for name, others in COUNTRIES.items() for other in others}
AMOUNT = re.compile(
    r"(?P<sign>[$€])?\s?\b(?P<number>\d{1,6}(?:[.,]\d{1,2})?)"
    r"[\s-]?(?P<unit>[$€¢]|(?:euro ?)?cents?\b|cts?\b|c\b|euros?\b|dollars?\b|[^\W\d_]+)?"
)


@lru_cache(maxsize=4096)
def country(text: str) -> str:
    key = plain(text) if text else ""
    return _COUNTRY.get(key, key)


@lru_cache(maxsize=4096)
def value(text: str) -> str:
    """The same for "25 cents", "25¢", "25c" and "$0.25"."""
    found = AMOUNT.search(text.casefold()[:LONGEST])
    if not found or not (unit := found["unit"] or found["sign"]):
        return plain(text) if text else ""
    many = float(found["number"].replace(",", "."))
    unit = "cent" if unit in ("¢", "c", "ct", "cts") or "cent" in unit else unit
    unit = {"$": "dollar", "€": "euro"}.get(unit, unit).removesuffix("s")
    if unit == "dollar" or unit == "euro" and many < 1:
        many, unit = many * 100, "cent"
    return f"{many:g}{unit}"


def _value_in(title: str) -> str:
    found = AMOUNT.search(title)
    known = found and found["unit"] and re.match(r"[$€¢]|(euro ?)?cent|euro|dollar", found["unit"])
    return value(found[0]) if known else ""


@dataclass(frozen=True)
class Facts:
    """What tells where a stamp belongs."""

    country: str
    value: str
    year: int | None
    words: str
    number: str  # in a catalogue
    title: str


def number(text: str) -> str:
    """Only the number itself: "Scott 120" and "120" are one, since a book goes by one catalogue."""
    return plain(text.split()[-1]) if text.split() else ""


def facts_of(told: Told) -> Facts:
    """For Here.alike(): someone with thousands of stamps has many of the same, so each is looked at once."""
    data, title, year = told.data, told.title[:LONGEST], told.year
    if year is None and (dated := re.search(r"\b(1[89]\d\d|20\d\d)\b", title)):
        year = int(dated[1])
    said = (title, data.get("variety"), told.series)
    return Facts(
        country=country(told.maker),
        value=value(str(data.get("face_value") or "")) or _value_in(title.casefold()),
        year=year,
        words=plain(" ".join(str(text)[:LONGEST] for text in said if text)),
        number=number(str(data.get("catalogue_number") or "")),
        title=plain(title),
    )
