"""Reads what a shop's page says about the thing it sells, from the data shops put there for search engines and
link previews: schema.org's Product as JSON-LD, and OpenGraph. Pages that have neither tell nothing."""

import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import requests

from hoardstuff.inventory import covers, identifiers

from .stores import AMAZON

MOST = 3 * 1024 * 1024  # of a page that is looked at
MOST_MONEY = 10**8
PRODUCTS = {"Product", "ProductGroup", "IndividualProduct", "ProductModel", "Book", "Movie", "MusicAlbum", "VideoGame"}


class Unreadable(Exception):
    """The shop didn't give its page. Many refuse programs."""


@dataclass
class Page:
    title: str = ""
    maker: str = ""
    identifier: str = ""
    shop: str = ""
    picture: str = ""
    price: Decimal | None = None
    currency: str = ""


class _Reader(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta, self.blocks, self.title = {}, [], ""
        self._in = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and (name := attrs.get("property") or attrs.get("name")):
            self.meta.setdefault(name.lower(), attrs.get("content") or "")
        elif tag == "script" and (attrs.get("type") or "").strip().lower() == "application/ld+json":
            self._in = "data"
            self.blocks.append("")
        elif tag == "title" and not self.title:
            self._in = "title"

    def handle_endtag(self, tag):
        self._in = ""

    def handle_data(self, data):
        if self._in == "data":
            self.blocks[-1] += data
        elif self._in == "title":
            self.title += data


def _text(value, longest: int = 300) -> str:
    """A name in any of the ways schema.org allows: words, a thing with a name, or several."""
    if isinstance(value, list):
        return ", ".join(filter(None, (_text(one) for one in value[:5])))[:longest]
    if isinstance(value, dict):
        value = value.get("name") or value.get("url") or value.get("contentUrl")
    return " ".join(value.split())[:longest] if isinstance(value, str) else ""


def _nodes(data):
    """Everything in a block that may be a product."""
    for one in data if isinstance(data, list) else [data]:
        if isinstance(one, dict):
            yield one
            for inner in ("@graph", "mainEntity", "hasVariant"):
                if inner in one:
                    yield from _nodes(one[inner])


def _money(value) -> Decimal | None:
    text = re.sub(r"[^\d.,]", "", str(value))
    if re.fullmatch(r"\d{1,3}(\.\d{3})*,\d{1,2}|\d+,\d{1,2}", text):  # 1.299,50
        text = text.replace(".", "").replace(",", ".")
    try:
        found = Decimal(text.replace(",", "")).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None
    return found if 0 < found < MOST_MONEY else None


def _offer(offers) -> tuple[Decimal | None, str]:
    """The first price that is offered, or the lowest where the shop sums them up."""
    for one in offers if isinstance(offers, list) else [offers]:
        if not isinstance(one, dict):
            continue
        inner = one.get("priceSpecification")
        for part in (one, *(inner if isinstance(inner, list) else [inner])):
            if isinstance(part, dict):
                price = _money(part.get("price") or part.get("lowPrice") or "")
                currency = str(part.get("priceCurrency") or one.get("priceCurrency") or "").upper()
                if price and re.fullmatch(r"[A-Z]{3}", currency):
                    return price, currency
        if "offers" in one and (found := _offer(one["offers"]))[0]:
            return found
    return None, ""


def read(text: str, url: str = "") -> Page:
    """What the page says. Nothing in it is trusted to be of the right kind."""
    reader = _Reader()
    reader.feed(text)
    found = Page(shop=_text(reader.meta.get("og:site_name", ""), 80))
    for block in reader.blocks:
        try:
            nodes = list(_nodes(json.loads(block, strict=False)))
            for node in nodes:
                kinds = node.get("@type")
                if PRODUCTS.isdisjoint(kinds if isinstance(kinds, list) else [str(kinds)]):
                    continue
                found.title = found.title or _text(node.get("name"))
                found.maker = found.maker or _text(node.get("author") or node.get("brand"))
                pictures = node.get("image")
                picture = pictures[0] if isinstance(pictures, list) and pictures else pictures
                found.picture = found.picture or _text(picture, 2000)
                for key in ("isbn", "gtin13", "gtin12", "gtin", "gtin8"):
                    found.identifier = found.identifier or identifiers.parse(str(node.get(key) or "")) or ""
                if found.price is None:
                    found.price, found.currency = _offer(node.get("offers"))
        except ValueError, RecursionError, TypeError:
            continue
    meta = reader.meta
    found.title = found.title or _text(meta.get("og:title") or reader.title)
    found.picture = found.picture or meta.get("og:image", "").strip()
    if found.picture:
        found.picture = urljoin(url, found.picture).replace("http://", "https://", 1)
    if found.price is None:
        for start in ("product:price", "og:price"):
            price, currency = _money(meta.get(f"{start}:amount", "")), meta.get(f"{start}:currency", "").strip().upper()
            if price and re.fullmatch(r"[A-Z]{3}", currency):
                found.price, found.currency = price, currency
                break
    return found


def ask(url: str) -> Page:
    """The page at an address someone gave. covers.download keeps to public https addresses."""
    host = (urlsplit(url).hostname or "").lower()
    if AMAZON.fullmatch(host) or host in ("amzn.to", "amzn.eu", "a.co"):
        raise Unreadable  # its conditions of use rule out programs that gather data from its pages
    try:
        raw = covers.download(url)[:MOST]
    except (covers.BadPicture, requests.RequestException) as exc:
        raise Unreadable from exc
    named = re.search(rb"""charset=["']?([\w-]+)""", raw[:4096])
    try:
        text = raw.decode(named[1].decode() if named else "utf-8", errors="replace")
    except LookupError:
        text = raw.decode(errors="replace")
    try:
        return read(text, url)
    except (ValueError, AssertionError) as exc:  # broken HTML, or an address in it that can't be one
        raise Unreadable from exc
