"""What a coin or a stamp says it is, made the same however someone writes it."""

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
# What people call a face value.
VALUES = {
    "penny": "1cent", "cent": "1cent", "nickel": "5cent", "dime": "10cent", "quarter": "25cent",
    "quarterdollar": "25cent", "half": "50cent", "halfdollar": "50cent", "dollar": "100cent", "silverdollar": "100cent",
}  # fmt: skip
IN_TITLE = re.compile(r"\b(half dollar|quarter|dime|nickel|penny|cent|dollar)\b")
NUMBERS = {
    "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "twenty": 20, "twenty five": 25, "fifty": 50, "half": 0.5,
}  # fmt: skip
AMOUNT = re.compile(
    rf"(?P<sign>[$€])?\s?\b(?P<number>\d{{1,6}}(?:[.,]\d{{1,2}})?|{'|'.join(sorted(NUMBERS, key=len, reverse=True))})"
    r"[\s-]?(?P<unit>[$€¢]|(?:euro ?)?cents?\b|cts?\b|c\b|euros?\b|dollars?\b|[^\W\d_]+)?"
)
MINTS = {
    "philadelphia": "P", "denver": "D", "sanfrancisco": "S", "westpoint": "W", "neworleans": "O", "carsoncity": "CC",
}  # fmt: skip


@lru_cache(maxsize=4096)
def country(text: str) -> str:
    key = plain(text) if text else ""
    return _COUNTRY.get(key, key)


@lru_cache(maxsize=4096)
def value(text: str) -> str:
    """The same for "25 cents", "25¢", "$0.25" and "Quarter"."""
    if not text:
        return ""
    if known := VALUES.get(plain(text)):
        return known
    found = AMOUNT.search(text.casefold()[:LONGEST])
    if not found or not (unit := found["unit"] or found["sign"]):
        return plain(text)
    many = float(NUMBERS.get(found["number"]) or found["number"].replace(",", "."))
    unit = "cent" if unit in ("¢", "c", "ct", "cts") or "cent" in unit else unit
    unit = {"$": "dollar", "€": "euro"}.get(unit, unit).removesuffix("s")
    if unit == "dollar" or unit == "euro" and many < 1:
        many, unit = many * 100, "cent"
    return f"{many:g}{unit}"


def _value_in(title: str) -> str:
    found = AMOUNT.search(title)
    if found and found["unit"] and re.match(r"[$€¢]|(euro ?)?cent|euro|dollar", found["unit"]):
        return value(found[0])
    named = IN_TITLE.search(title)
    return value(named[0]) if named else ""


@lru_cache(maxsize=8192)
def words(text: str) -> str:
    """The letters and digits of a title or a variety, with the ways that collectors write some of them made one."""
    text = text.casefold().replace("ʻ", "")
    text = re.sub(r"\b(double die|dd[or])\b", "doubled die", text)
    text = re.sub(r"\btype ii\b", "type 2", re.sub(r"\btype i\b", "type 1", text))
    text = re.sub(r"\bthree\b", "3", text).replace("legged", "legs")
    over = re.sub(r"(\d)/\d{0,3}(\d)\b", r"\1 over \2", text)
    over = re.sub(r"\b([a-z])/([a-z])\b", r"\1 over \2", over)
    return plain(text) if over == text else f"{plain(text)}|{plain(over)}"


@dataclass(frozen=True)
class Facts:
    """What tells where a coin or a stamp belongs."""

    country: str
    value: str
    year: int | None
    mint: str  # as it is on the coin, so empty for none
    words: str
    number: str
    title: str
    coin: bool  # and not a banknote or a medal


def number(text: str) -> str:
    """Only the number itself: "Scott 120" and "120" are one, since a book goes by one catalogue."""
    return plain(text.split()[-1]) if text.split() else ""


def facts_of(told: Told) -> Facts:
    """For Here.alike(): someone with thousands of coins has many of the same, so each is looked at once."""
    data, title = told.data, told.title[:LONGEST]
    year, mint = told.year, str(data.get("mint_mark") or "").strip()
    dated = re.search(r"\b(1[5-9]\d\d|20\d\d)(?:[- ]?([A-Z]|CC)\b)?", title)
    if dated and year in (None, int(dated[1])):
        year, mint = int(dated[1]), mint or dated[2] or ""
    said = (title, data.get("variety"), told.series, data.get("material"))
    return Facts(
        country=country(told.maker),
        value=value(str(data.get("face_value") or "")) or _value_in(title.casefold()),
        year=year,
        mint=MINTS.get(plain(mint), mint.upper()) if mint else "",
        words=words(" , ".join(str(text)[:LONGEST] for text in said if text)),
        number=number(str(data.get("catalogue_number") or "")),
        title=plain(title),
        coin=data.get("kind") in (None, "", "Coin"),
    )
