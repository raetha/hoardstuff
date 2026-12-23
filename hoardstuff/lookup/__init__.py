"""Finds a thing's details from its barcode, ISBN or title.

find() asks the sources that suit a kind of collection, in order of how much they know, and stops
at the first that answers. A source that fails is named in the result, never raised."""

import re
from dataclasses import dataclass, field

from hoardstuff.inventory import identifiers

from .candidate import BadCandidate, Candidate
from .http import SourceError
from .sources import ALL, BoardGameGeek, GoogleBooks, MusicBrainz, OpenLibrary, Tmdb, UpcItemDb, Wikidata

__all__ = [
    "ASKED_AGAIN", "BadCandidate", "Candidate", "Result", "SourceError", "again", "enrich", "find", "ready",
    "source_name",
]  # fmt: skip

# The sources whose own record of a thing can be asked for again.
ASKED_AGAIN = [key for key, source in ALL.items() if hasattr(source, "by_id")]


@dataclass
class Result:
    query: str
    identifier: str | None = None
    candidates: list[Candidate] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    product: str = ""  # what a shop calls the scanned thing, when that is all the barcode gave

    def ask(self, call, *args) -> list[Candidate]:
        try:
            return call(*args)
        except SourceError as exc:
            self.problems.append(str(exc))
            return []

    @property
    def certain(self) -> bool:
        """One thing with exactly this barcode, so nobody needs to choose."""
        return len(self.candidates) == 1 and self.candidates[0].exact and not self.product


def source_name(key: str) -> str:
    return ALL[key].name if key in ALL else ""


def _by_title(kind: str, text: str, result: Result) -> list[Candidate]:
    if kind == "books":
        return result.ask(OpenLibrary.search, text) or result.ask(GoogleBooks.search, text)
    if kind == "music":
        return result.ask(MusicBrainz.search, text)
    if kind == "screen":
        return (Tmdb.ready() and result.ask(Tmdb.search, text)) or result.ask(Wikidata.search, text, kind)
    if kind == "boardgames":
        return (BoardGameGeek.ready() and result.ask(BoardGameGeek.search, text)) or result.ask(
            Wikidata.search, text, kind
        )
    return []


FORMATS = (("4k|ultra hd|uhd", "4K Ultra HD"), ("blu-?ray", "Blu-ray"), ("dvd", "DVD"))
SHOP_WORDS = (
    r"\b(4k|ultra ?hd|uhd|blu-?ray|dvd|digital (copy|code|hd)|widescreen|full ?screen|"
    r"(special|collector'?s|anniversary|limited|deluxe|\d+(st|nd|rd|th)) edition|\d+[- ]discs?( set)?|new|sealed)\b"
)
GAME_WORDS = r"\b((family|strategy|party|classic|cooperative|adult) )*(board|card|tabletop|dice) games?\b"
GAME_TAIL = r"\b(for (ages|kids|adults|families|\d)|ages \d|\d+\s*(-|to)\s*\d+ players).*"


def product_title(shop_title: str, kind: str = "") -> str:
    """The name of the work in a shop's title, such as "Heat (Blu-ray + Digital) [1995]"."""
    text = re.sub(r"[(\[{].*?[)\]}]", " ", shop_title)
    if kind == "boardgames":
        text = re.sub(GAME_TAIL, " ", text, flags=re.IGNORECASE)
        text = re.sub(GAME_WORDS, " ", text, flags=re.IGNORECASE)
    text = re.sub(SHOP_WORDS, " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*[-|/+,:]+(?=\s*$)|\s[-|/+,:]+(?=\s)", " ", text)
    return re.sub(r"\s+", " ", text).strip(" -:,") or shop_title


def _by_shop_title(kind: str, shop_title: str, result: Result) -> list[Candidate]:
    """Looks for the whole name, then for less of it: shops add words the sources don't have."""
    name = product_title(shop_title, kind)
    shorter = re.split(r"\s*[:|]\s|\s-\s", name)[0]
    for attempt in dict.fromkeys((name, shorter, " ".join(shorter.split()[:2]))):
        if found := _by_title(kind, attempt, result):
            return found
        if result.problems:
            break
    return []


def _product_format(shop_title: str) -> str:
    return next((name for words, name in FORMATS if re.search(words, shop_title, re.IGNORECASE)), "")


def _by_product(kind: str, barcode: str, result: Result) -> list[Candidate]:
    """For sources that don't know barcodes: ask what the product is called, then look for that."""
    products = result.ask(UpcItemDb.by_identifier, barcode)
    if not products or kind == "barcode":
        return products
    shop_title = products[0].title
    found = _by_shop_title(kind, shop_title, result)
    if not found:
        # Only a shop's name for it, so worth a look before it is saved.
        products[0].exact = False
        return products
    result.product = shop_title
    for candidate in found:
        candidate.identifier = barcode
        candidate.exact = False
        if kind == "screen" and (fmt := _product_format(shop_title)):
            candidate.data["format"] = fmt
    return found


def ready(source: str) -> bool:
    """Whether it can be asked: some need a key first."""
    return getattr(ALL[source], "ready", lambda: True)()


def find(kind: str, query: str, *, shops: bool = True) -> Result:
    """Without *shops*, a barcode the sources don't know isn't looked for by the name shops give it."""
    result = Result(query, identifiers.parse(query))
    if not result.identifier:
        result.candidates = _by_title(kind, query, result)
        return result
    code, found = result.identifier, []
    if kind == "books" and identifiers.is_isbn(code):
        found = result.ask(OpenLibrary.by_identifier, code) or result.ask(GoogleBooks.by_identifier, code)
    elif kind == "music":
        found = result.ask(MusicBrainz.by_identifier, code)
    result.candidates = found or (_by_product(kind, code, result) if shops else [])
    return result


def enrich(found: Candidate) -> Candidate:
    """Adds what the source only gives for one thing at a time. Without it, what was found still counts."""
    more = getattr(ALL.get(found.source), "enrich", None)
    if more:
        try:
            return more(found)
        except SourceError:
            pass
    return found


def again(source: str, source_id: str, kind: str) -> Candidate | None:
    """What a source says now about something it found before. None when it no longer has it.

    Unlike find() and enrich() this raises SourceError, so the caller knows to try later."""
    asked = ALL[source]
    found = asked.by_id(source_id, kind) if source_id else None
    return asked.enrich(found) if found and hasattr(asked, "enrich") else found
