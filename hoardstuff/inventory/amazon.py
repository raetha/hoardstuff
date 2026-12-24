"""Links to a thing's own page at Amazon. Nothing here asks Amazon anything: its conditions rule out programs that
read its pages, and its API is only for partners with sales.

What a thing keeps is either Amazon's number alone, "B00005JLXH", which a source gave without saying for which
country, or the page that someone chose, "amazon.co.uk/dp/B00005JLXH"."""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from . import identifiers

COUNTRIES = (
    "com", "ca", "com.mx", "com.br", "co.uk", "ie", "de", "fr", "it", "es", "nl", "com.be", "pl", "se", "com.tr",
    "ae", "sa", "eg", "co.za", "in", "co.jp", "sg", "com.au",
)  # fmt: skip
SHORT = ("amzn.to", "amzn.eu", "amzn.asia", "a.co")  # these only lead somewhere when Amazon is asked
SITE = re.compile(r"(?:www\.)?amazon\.((?:com?\.)?[a-z]{2,3})")
HOST = re.compile(rf"(?:(?:www|m|smile)\.)?amazon\.({'|'.join(map(re.escape, COUNTRIES))})")
NUMBER = r"B[0-9A-Z]{9}|[0-9]{9}[0-9X]"
PAGE = re.compile(rf"/(?:dp|d|product|asin|offer-listing)/({NUMBER})(?=/|$)", re.IGNORECASE)
UNPRINTED = ("Ebook", "Audiobook", "Digital")  # Amazon has numbers of its own for these


@dataclass(frozen=True)
class Page:
    url: str
    sure: bool  # it is this very thing, in this country. Otherwise a search is worth having beside it.


def country(site: str) -> str:
    """Which Amazon the server's setting names, such as co.uk. Empty when it is to be left out."""
    found = SITE.fullmatch(site.strip().lower())
    return found[1] if found else ""


def is_amazon(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return bool(SITE.fullmatch(host) or HOST.fullmatch(host)) or host in SHORT


def parse(text: str) -> str:
    """What to keep of the address of a page there, or of a number. Empty when it is neither."""
    text = text.strip()
    if re.fullmatch(NUMBER, text.upper()):
        return text.upper()
    try:
        address = urlsplit(text if "://" in text else f"https://{text}")
        host = HOST.fullmatch((address.hostname or "").lower())
    except ValueError:
        return ""
    found = PAGE.search(address.path) if host and address.scheme in ("http", "https") else None
    return f"amazon.{host[1]}/dp/{found[1].upper()}" if found else ""


def page(kept: str, identifier: str, made_as: str, site: str) -> Page | None:
    """Where Amazon sells it, as far as that is known: the page someone chose, or else that of a printed book, whose
    number there is its ISBN, or else the number that a source gave. *made_as* is its format."""
    kept, here = parse(kept or ""), country(site)
    if "/" in kept:
        return Page(f"https://www.{kept}", True)
    if not here:
        return None
    if made_as not in UNPRINTED and (isbn := identifiers.isbn10(identifier)):
        return Page(f"https://www.amazon.{here}/dp/{isbn}", True)
    return Page(f"https://www.amazon.{here}/dp/{kept}", False) if kept else None
