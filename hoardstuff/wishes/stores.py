"""Pages and searches at shops for a thing, by what kind of thing it is. These are only links:
nothing is asked at a shop until someone follows one."""

import re
from dataclasses import dataclass
from urllib.parse import quote_plus

from hoardstuff.inventory import amazon, identifiers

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


def words(thing, kind: str) -> str:
    """What to search for. An ISBN names one edition everywhere; shops know other barcodes less often than titles."""
    if identifiers.is_isbn(thing.identifier):
        return thing.identifier
    parts = [thing.title]
    if kind in ("books", "music", "lego"):
        parts.insert(0, re.split(r"[,;]", thing.maker)[0])
    if kind == "videogames":
        parts.append(thing.open_value("platform"))
    if kind in ("screen", "music"):
        parts.append(thing.open_value("format"))
    return " ".join(str(part) for part in parts if part)


def at_amazon(thing, kind: str, kept: str, site: str) -> tuple[str, str]:
    """Its page there and a search for it, each empty when there is none to show."""
    page, country = amazon.page(kept, thing.identifier, thing.open_value("format"), site), amazon.country(site)
    search = f"https://www.amazon.{country}/s?k={quote_plus(words(thing, kind))}" if country else ""
    return page.url if page else "", "" if page and page.sure else search


def of_wish(wish, amazon_site: str) -> tuple[str, list[Shop]]:
    """Its page at Amazon, if that is known, and searches at the shops that may have it."""
    kind = wish.type.lookup if wish.type else ""
    country = amazon.country(amazon_site) or "com"
    page, search = at_amazon(wish, kind, wish.found.get("amazon", ""), amazon_site)
    if any(amazon.is_amazon(link.url) for link in wish.links.all()):
        page = search = ""  # its owner chose the page
    asked, found = quote_plus(words(wish, kind)), []
    if kind == "books" and country in BOOKSHOP:
        found.append(("Bookshop.org", f"https://{BOOKSHOP[country]}/search?keywords={{}}"))
    found += SHOPS.get(kind, [])
    if kind == "videogames" and wish.open_value("platform") in COMPUTERS:
        found.append(STEAM)
    found.append(("eBay", f"https://www.ebay.{country if country in EBAY else 'com'}/sch/i.html?_nkw={{}}"))
    shops = [Shop(name, url.format(asked)) for name, url in found]
    return page, [Shop("Amazon", search), *shops] if search else shops
