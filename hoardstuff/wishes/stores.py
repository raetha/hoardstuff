"""Searches at shops for a wish, by what kind of thing it is. These are only links: nothing is asked at a shop
until someone follows one."""

import re
from dataclasses import dataclass
from urllib.parse import quote_plus

from hoardstuff.inventory import identifiers

AMAZON = re.compile(r"(?:www\.)?amazon\.((?:com?\.)?[a-z]{2,3})")
EBAY = {"com", "co.uk", "ca", "com.au", "de", "fr", "it", "es", "nl", "pl", "ie", "at", "ch"}
BOOKSHOP = {"com": "bookshop.org", "co.uk": "uk.bookshop.org"}

# By a type's lookup. {} is where the words go.
SHOPS = {
    "books": [("AbeBooks", "https://www.abebooks.com/servlet/SearchResults?kn={}")],
    "music": [
        ("Discogs", "https://www.discogs.com/search/?type=all&q={}"),
        ("Bandcamp", "https://bandcamp.com/search?q={}"),
    ],
    "lego": [
        ("LEGO", "https://www.lego.com/en-us/search?q={}"),
        ("BrickLink", "https://www.bricklink.com/v2/search.page?q={}"),
    ],
    "cards": [("TCGplayer", "https://www.tcgplayer.com/search/all/product?q={}")],
}
STEAM = ("Steam", "https://store.steampowered.com/search/?term={}")
COMPUTERS = ("Windows", "Mac", "Linux")


@dataclass(frozen=True)
class Shop:
    name: str
    url: str


def words(wish) -> str:
    """What to search for. An ISBN names one edition everywhere; shops know other barcodes less often than titles."""
    if identifiers.is_isbn(wish.identifier):
        return wish.identifier
    kind = wish.type.lookup if wish.type else ""
    parts = [wish.title]
    if kind in ("books", "music", "lego"):
        parts.insert(0, re.split(r"[,;]", wish.maker)[0])
    if kind == "videogames":
        parts.append(wish.open_value("platform"))
    if kind in ("screen", "music"):
        parts.append(wish.open_value("format"))
    return " ".join(str(part) for part in parts if part)


def shops_for(wish, amazon_site: str) -> list[Shop]:
    kind = wish.type.lookup if wish.type else ""
    site = AMAZON.fullmatch(amazon_site.strip().lower())
    country = site[1] if site else "com"
    found = [("Amazon", f"https://www.amazon.{country}/s?k={{}}")] if site else []
    if kind == "books" and country in BOOKSHOP:
        found.append(("Bookshop.org", f"https://{BOOKSHOP[country]}/search?keywords={{}}"))
    found += SHOPS.get(kind, [])
    if kind == "videogames" and wish.open_value("platform") in COMPUTERS:
        found.append(STEAM)
    found.append(("eBay", f"https://www.ebay.{country if country in EBAY else 'com'}/sch/i.html?_nkw={{}}"))
    asked = quote_plus(words(wish))
    return [Shop(name, url.format(asked)) for name, url in found]
