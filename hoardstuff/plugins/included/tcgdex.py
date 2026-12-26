import re
from collections.abc import Callable, Iterator
from decimal import Decimal
from urllib.parse import quote, urlencode

from django.utils.translation import gettext_lazy as _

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
    beyond,
    card_words,
    fetch,
    joined,
    read_json,
    year,
)

FINISHES = {"normal": "Regular", "holo": "Foil", "reverse": "Reverse holo"}
# What TCGplayer calls its prices, for a first edition and for any other.
FIRST = {"Regular": ["1st-edition"], "Foil": ["1st-edition-holofoil"]}
LATER = {
    "Regular": ["normal", "unlimited"], "Foil": ["holofoil", "unlimited-holofoil"],
    "Reverse holo": ["reverse-holofoil"],
}  # fmt: skip


def _plain(number: str) -> str:
    """Cards of newer sets have 004 on them where people type 4."""
    return number.casefold().lstrip("0")


class TcgDex(Plugin):
    """Pokémon cards in English. Every printing is a card of its own there."""

    key, name, kinds, only = "tcgdex", "TCGdex", ("cards",), "Pokémon"
    about, site = _("Pokémon cards, by name, set and number."), "https://tcgdex.dev"
    rank = 10
    pictures_a_second = 10
    price_days = 3  # it has new ones every day, but takes a request for each card
    prices_own = True

    @classmethod
    def _get(cls, path: str, kind: type = dict, **params):
        return read_json(cls.name, fetch(cls.name, f"https://api.tcgdex.net/v2/en/{path}", params), kind)

    @classmethod
    def _sets(cls) -> dict[str, str]:
        """The name of each set, by its id. Not those of the game for phones, which has cards nobody can hold."""
        on_phones = {found["id"] for found in cls._get("series/tcgp").get("sets", [])}
        return {found["id"]: found["name"] for found in cls._get("sets", list) if found["id"] not in on_phones}

    @classmethod
    def _of_size(cls, size: int) -> set[str]:
        return {
            found["id"] for found in cls._get("sets", list) if (found.get("cardCount") or {}).get("official") == size
        }

    @staticmethod
    def _set_id(card: dict) -> str:
        return card["id"].removesuffix(f"-{card.get('localId') or ''}")

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        name, number = card_words(words)
        sets, wanted = cls._sets(), words.publisher.casefold().strip()
        within = {key for key, called in sets.items() if wanted in (key.casefold(), called.casefold())}
        within = within or {key for key, called in sets.items() if wanted in called.casefold()}
        if name:
            found = cls._get("cards", list, name=name)
        elif wanted:
            found = [card for key in sorted(within)[:5] for card in cls._get(f"sets/{quote(key)}").get("cards", [])]
        else:
            return []
        found = [
            card for card in found
            if cls._set_id(card) in within
            and (not number or _plain(str(card["localId"])) == _plain(number))
        ]  # fmt: skip
        # The 102 in "4/102" is how many cards the set says it has, which tells sets apart.
        size = re.search(r"\d/(\d+)", f"{words.title or words.text} {words.number}")
        of_size = cls._of_size(int(size[1])) if size else set()
        found.sort(key=lambda card: (card["name"].casefold() != name.casefold(), cls._set_id(card) not in of_size))
        return [cls._card(card, sets) for card in found[(page - 1) * PAGE : page * PAGE]]

    @classmethod
    def whole_series(cls, name: str, things: list[Candidate], kind: str) -> WholeSeries | None:
        key = next((key for key, called in cls._sets().items() if called.casefold() == name.casefold()), None)
        if not key:
            return None
        its_set = cls._get(f"sets/{quote(key)}")
        printed, members = (its_set.get("cardCount") or {}).get("official"), []
        for card in its_set.get("cards") or []:
            one = cls._card(card, {key: name})
            members.append(
                Member(
                    one.title, one.source_id, one.series_number, date=its_set.get("releaseDate") or "",
                    beside=beyond(one.series_number, printed), cover_url=one.cover_url,
                )
            )  # fmt: skip
        return WholeSeries(its_set.get("name") or name, members)

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        card = cls._get(f"cards/{quote(source_id)}")
        return cls._card(card, {}) if card.get("id") else None

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        """A search only gives the name, the number and a picture."""
        card = cls._get(f"cards/{quote(found.source_id)}")
        its_set = cls._get(f"sets/{quote((card.get('set') or {}).get('id') or '-')}")
        rarity = card.get("rarity") or ""
        attacks = [
            f"{attack.get('name') or ''}: {attack.get('effect') or attack.get('damage') or ''}".strip(": ")
            for attack in card.get("attacks") or []
        ]
        found.year = year(its_set.get("releaseDate"))
        found.data |= {
            "rarity": "" if rarity == "None" else rarity,
            "artist": card.get("illustrator") or "",
            "language": "English",
            "kind": joined(
                [card.get("category"), *(card.get("types") or []), card.get("stage"), card.get("trainerType")]
            ),
            "finish": printed[0] if len(printed := cls._printed(card)) == 1 else "",
            "rules": card.get("effect") or "\n".join(attacks),
        }
        return found

    def scan_of(self, source_id: str, side: int, picture: str) -> str:
        return f"{picture}/low.webp" if picture else ""

    def every_card(self, ask: Callable) -> Iterator[Listed]:
        root = "https://api.tcgdex.net/v2/en"
        on_phones = {found["id"] for found in ask(f"{root}/series/tcgp").json()["sets"]}
        sets = {}
        for card in ask(f"{root}/cards").json():
            its_set = self._set_id(card)
            if not card.get("image") or its_set in on_phones:
                continue
            if its_set not in sets:
                try:
                    sets[its_set] = ask(f"{root}/sets/{quote(its_set)}").json()
                except SourceError:
                    sets[its_set] = {}
            about = sets[its_set]
            code = (about.get("abbreviation") or {}).get("official") or its_set
            size = (about.get("cardCount") or {}).get("official")
            # As it is on the card: 4/102.
            number = f"{card['localId']}/{size}" if size else str(card["localId"])
            printed = Printed(card["name"], code, number, (about.get("releaseDate") or "")[:4], card["image"])
            yield Listed(card["id"], f"{card['image']}/low.webp", printed)

    def worth(self, thing: Thing, currency: str) -> Worth | None:
        if thing.source != self.key or not as_priced(thing):
            return None
        card = self._get(f"cards/{quote(thing.source_id)}")
        printed = self._printed(card)
        # Without a word on the finish, the plainest it was printed in.
        finish = thing.data.get("finish") or next(iter(printed), "")
        first = bool(re.search(r"\b(1st|first)\b", str(thing.data.get("edition") or ""), re.IGNORECASE))
        prices = card.get("pricing") or {}
        found = [
            (self._in_dollars(prices.get("tcgplayer") or {}, finish, first), "USD"),
            # Cardmarket has one price for both editions, which would be far too low for a first one.
            (None if first else self._in_euros(prices.get("cardmarket") or {}, finish, printed), "EUR"),
        ]
        if currency == "EUR":
            found.reverse()
        about = f"{finish}, 1st edition" if first else finish
        return next((Worth(Decimal(str(price)), money, about) for price, money in found if price), None)

    def price_page(self, thing: Thing, currency: str) -> str:
        if currency == "EUR":
            asked = urlencode({"searchString": f"{thing.title} {thing.series}".strip()})
            return f"https://www.cardmarket.com/en/Pokemon/Products/Search?{asked}"
        return super().price_page(thing, currency)

    @staticmethod
    def _in_dollars(prices: dict, finish: str, first: bool) -> float | None:
        names = (FIRST if first else LATER).get(finish, [])
        return next((price for name in names if (price := (prices.get(name) or {}).get("marketPrice"))), None)

    @staticmethod
    def _in_euros(prices: dict, finish: str, printed: list[str]) -> float | None:
        """It has a price for the plainest finish of a card, and one for the shinier version of that."""
        plainest = finish == "Regular" or (finish == "Foil" and "Regular" not in printed)
        if finish not in FINISHES.values() or (not plainest and len(printed) == len(FINISHES)):
            return None  # with three finishes, nothing says which shiny one it means
        return prices.get("trend" if plainest else "trend-holo")

    @staticmethod
    def _printed(card: dict) -> list[str]:
        """The finishes it came in, as the type calls them."""
        there = card.get("variants") or {}
        return [name for key, name in FINISHES.items() if there.get(key)]

    @classmethod
    def _card(cls, card: dict, sets: dict) -> Candidate:
        number, picture = str(card.get("localId") or ""), card.get("image") or ""
        series = (card.get("set") or {}).get("name") or sets.get(cls._set_id(card), "")
        return Candidate(
            title=card["name"],
            maker=cls.only,
            series=series,
            series_number=number,
            data={"release": f"{series} {number}"},  # only shown among the results
            cover_url=f"{picture}/low.webp" if picture else "",
            cover_full=f"{picture}/high.webp" if picture else "",
            source=cls.key,
            source_id=card["id"],
            finishes=printed if len(printed := cls._printed(card)) > 1 else [],
        )
