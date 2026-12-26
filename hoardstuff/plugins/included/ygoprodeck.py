import re
from collections.abc import Callable, Iterator
from decimal import Decimal, InvalidOperation

from django.utils.translation import gettext_lazy as _

from hoardstuff.lookup.http import KEEP
from hoardstuff.plugins import (
    PAGE,
    Candidate,
    Listed,
    Member,
    Plugin,
    Printed,
    SourceError,
    Thing,
    WholeSeries,
    Words,
    Worth,
    as_priced,
    at_tcgplayer,
    card_words,
    fetch,
    read_json,
    year,
)


class YgoProDeck(Plugin):
    """Yu-Gi-Oh! cards. The same card is in many sets, so those are the editions to pick from.

    Its pictures may be kept but not shown straight from there, so results have none until one is added."""

    key, name, kinds, only = "ygoprodeck", "YGOPRODeck", ("cards",), "Yu-Gi-Oh!"
    about, site = _("Yu-Gi-Oh! cards, with every set they are in."), "https://ygoprodeck.com"
    rank = 10
    pictures_a_second = 8  # it blocks who asks for over 20
    prices_together = 50
    price_days = 2  # it keeps its answers for that long
    prices_own = True

    @classmethod
    def _cards(cls, *, keep: int = KEEP, **params) -> list[dict]:
        try:
            body = fetch(cls.name, "https://db.ygoprodeck.com/api/v7/cardinfo.php", params, keep=keep)
        except SourceError as exc:
            if exc.status == 400:  # its way of saying that there is no such card
                return []
            raise
        return read_json(cls.name, body).get("data") or []

    @classmethod
    def _years(cls) -> dict[str, int | None]:
        body = fetch(cls.name, "https://db.ygoprodeck.com/api/v7/cardsets.php")
        return {found.get("set_name"): year(found.get("tcg_date")) for found in read_json(cls.name, body, list)}

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        name, number = card_words(words)
        wanted, number = words.publisher.casefold().strip(), number.upper()
        if name:
            cards = cls._cards(**{"fname" if len(name) > 2 else "name": name})
        elif wanted or re.fullmatch(r"[A-Z0-9]{2,5}-[A-Z]{0,2}\d{3}", number):
            # The letters before the dash say which set it is.
            code, body = number.partition("-")[0], fetch(cls.name, "https://db.ygoprodeck.com/api/v7/cardsets.php")
            sets = [
                found["set_name"] for found in read_json(cls.name, body, list)
                if (wanted in found["set_name"].casefold() if wanted else found.get("set_code") == code)
            ]  # fmt: skip
            cards = [card for its_set in sets[:3] for card in cls._cards(cardset=its_set)]
            cards = list({card["id"]: card for card in cards}.values())
        else:
            return []
        cards.sort(key=lambda card: card["name"].casefold() != name.casefold())
        if not wanted and not number:
            return [cls._card(card) for card in cards[(page - 1) * PAGE : page * PAGE]]
        found = [
            one for card in cards for one in cls._printings(card)
            if wanted in one.series.casefold() and (not number or one.series_number.endswith(number))
        ]  # fmt: skip
        return found[(page - 1) * PAGE : page * PAGE]

    @classmethod
    def whole_series(cls, name: str, things: list[Candidate], kind: str) -> WholeSeries | None:
        called = next((known for known in cls._years() if known and known.casefold() == name.casefold()), None)
        members = []
        for card in cls._cards(cardset=called) if called else []:
            # One card can be in a set more than once: shinier, or as LOB-005, LOB-EN005 and LOB-E008 for other
            # countries. The old ones with a single letter have an order of their own.
            printings = [one for one in cls._printings(card) if one.series == called]
            regions = [re.sub(r"\d+$", "", one.series_number.rpartition("-")[2]) for one in printings]
            first = min(regions, key=lambda region: (region not in ("", "EN"), region), default="")
            printings = [one for one, region in zip(printings, regions, strict=True) if region == first]
            for one in {one.series_number: one for one in reversed(printings)}.values():
                released = str(one.year or "")
                members.append(
                    Member(one.title, one.source_id, one.series_number, date=released, source_url=one.source_url)
                )
        return WholeSeries(called, members) if members else None

    @classmethod
    def has_editions(cls, found: Candidate) -> bool:
        return "|" not in found.source_id

    @classmethod
    def editions(cls, work: Candidate) -> tuple[list[Candidate], int]:
        found = [one for card in cls._cards(id=work.source_id) for one in cls._printings(card)]
        return found, len(found)

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        number, _mark, printing = source_id.partition("|")
        card = next(iter(cls._cards(id=number)), None)
        if not card or not printing:
            return cls._card(card) if card else None
        return next((one for one in cls._printings(card) if one.source_id == source_id), None)

    @classmethod
    def by_ids(cls, source_ids: list[str], kind: str) -> list[Candidate]:
        return [cls._card(card) for card in cls._cards(id=",".join(source_ids))]

    def every_card(self, ask: Callable) -> Iterator[Listed]:
        for card in ask("https://db.ygoprodeck.com/api/v7/cardinfo.php").json()["data"]:
            for picture in card.get("card_images") or []:
                yield Listed(str(card["id"]), picture["image_url_small"], Printed(card.get("name") or ""))

    @staticmethod
    def _printing_id(card: dict, its_set: dict) -> str:
        return f"{card['id']}|{its_set.get('set_code') or ''}|{its_set.get('set_rarity') or ''}"[:80]

    def _number(self, thing: Thing) -> str:
        """That of the card, when there can be a price for this one."""
        number, _mark, printing = thing.source_id.partition("|")
        return number if thing.source == self.key and printing and as_priced(thing) else ""

    def worth(self, thing: Thing, currency: str) -> Worth | None:
        number = self._number(thing)
        return self._price(self._cards(id=number), thing) if number else None

    def worths(self, things: list[Thing], currency: str) -> list[Worth | None]:
        numbers = [self._number(thing) for thing in things]
        asked = ",".join(dict.fromkeys(number for number in numbers if number))
        cards = {str(card["id"]): card for card in self._cards(id=asked, keep=0)} if asked else {}
        return [
            self._price([cards[number]], thing) if number in cards else None
            for number, thing in zip(numbers, things, strict=True)
        ]

    def price_page(self, thing: Thing, currency: str) -> str:
        return at_tcgplayer(self.game.tcgplayer, thing.title, thing.series_number)

    def _price(self, cards: list[dict], thing: Thing) -> Worth | None:
        for card in cards:
            for its_set in card.get("card_sets") or []:
                if self._printing_id(card, its_set) == thing.source_id:
                    try:
                        price = Decimal(str(its_set.get("set_price") or 0).replace(",", ""))
                    except InvalidOperation:
                        return None
                    return Worth(price, "USD", its_set.get("set_rarity") or "", card.get("ygoprodeck_url") or "")
        return None

    @classmethod
    def _printings(cls, card: dict) -> list[Candidate]:
        years, found = cls._years(), []
        for its_set in card.get("card_sets") or []:
            one, code, rarity = cls._card(card), its_set.get("set_code") or "", its_set.get("set_rarity") or ""
            one.source_id = cls._printing_id(card, its_set)
            one.series, one.series_number = its_set.get("set_name") or "", code
            one.year = years.get(one.series)
            one.data |= {"release": f"{one.series} {code}", "rarity": rarity}
            found.append(one)
        return found

    @classmethod
    def _card(cls, card: dict) -> Candidate:
        picture = next(iter(card.get("card_images") or []), {}).get("image_url") or ""
        return Candidate(
            title=card["name"],
            maker=cls.only,
            data={"kind": card.get("type") or "", "rules": card.get("desc") or ""},
            cover_full=picture,
            source=cls.key,
            source_id=str(card["id"]),
            source_url=card.get("ygoprodeck_url") or f"https://ygoprodeck.com/card/?search={card['id']}",
        )
