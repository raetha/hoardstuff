"""Pages and searches at shops for a thing, by what kind of thing it is. These are only links:
nothing is asked at a shop until someone follows one. Amazon and eBay have everything. The others are in the packages
of the types, where {q} is where the words go."""

import re
from dataclasses import dataclass
from urllib.parse import quote_plus

from hoardstuff import packages
from hoardstuff.inventory import amazon, identifiers

EBAY = {"com", "co.uk", "ca", "com.au", "de", "fr", "it", "es", "nl", "pl", "ie", "at", "ch"}


@dataclass(frozen=True)
class Shop:
    name: str
    url: str


def words(thing, kind: str) -> str:
    """What to search for. An ISBN names one edition everywhere; shops know other barcodes less often than titles."""
    if identifiers.is_isbn(thing.identifier):
        return thing.identifier
    parts = []
    for name in packages.about(kind).get("shop_words", ["title"]):
        if name == "maker":
            parts.append(re.split(r"[,;]", thing.maker)[0])  # the first of several
        else:
            parts.append(thing.title if name == "title" else thing.open_value(name.removeprefix("data.")))
    return " ".join(str(part) for part in parts if part)


def _shops(wish, kind: str, country: str):
    """The shops that the package of its type names and that suit this one thing, as (name, address)."""
    for shop in packages.about(kind).get("shops", ()):
        only = shop.get("only", {})
        address = shop["by_country"].get(country) if "by_country" in shop else shop["url"]
        if address and all(wish.open_value(way.removeprefix("data.")) in values for way, values in only.items()):
            yield shop["name"], address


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
    ebay = f"https://www.ebay.{country if country in EBAY else 'com'}/sch/i.html?_nkw={{q}}"
    asked = quote_plus(words(wish, kind))
    shops = [Shop(name, url.replace("{q}", asked)) for name, url in [*_shops(wish, kind, country), ("eBay", ebay)]]
    return page, [Shop("Amazon", search), *shops] if search else shops
