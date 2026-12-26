import json
import re
from decimal import Decimal
from urllib.parse import quote

from django.utils.translation import gettext_lazy as _

from hoardstuff.plugins import (
    PAGE,
    Candidate,
    Member,
    Plugin,
    Thing,
    WholeSeries,
    Words,
    Worth,
    as_priced,
    at_tcgplayer,
    beyond,
    card_words,
    fetch,
    read_json,
    terms,
    year,
)

ITS_PAGE = 175
FINISHES = {"nonfoil": "Regular", "foil": "Foil", "etched": "Etched foil"}
PRICES = {"Regular": "", "Foil": "_foil", "Etched foil": "_etched"}  # how the names of its prices end
# The sets whose cards don't say which set they are from, oldest first: with a black border, and with a white one.
# The page about each at mtg.wiki and Wikipedia's "Magic: The Gathering core sets, 1993-2007" say how they differ.
BLACK = {
    "lea": _("Black border and very round corners, rounder than on any later card. No year at the bottom."),
    "leb": _("Black border and corners like on later cards. No year at the bottom."),
    "ced": _("Black border and square corners. The back says Collectors' Edition in gold."),
    "cei": _("Black border and square corners. The back says International Edition in gold."),
    "fbb": _("Black border, 1994 at the bottom, and in French, German or Italian."),
    "4bb": _("Black border, 1995 at the bottom, and in a language such as Spanish, Portuguese or Japanese."),
}
WHITE = {
    "2ed": _("White border, and the frame inside it has a slanted edge, as if it stood out. No year at the bottom."),
    "3ed": _("White border, and a flat frame with a thin black line around it. Paler colours. No year at the bottom."),
    "sum": _("White border, and 1994 at the bottom. Darker colours than Revised."),
    "4ed": _("White border, and 1995 at the bottom."),
    "5ed": _("White border, and 1997 at the bottom."),
}
FOIL = _("Foil shines in rainbow colours all over when you tilt the card.")
MARK = _("On newer cards the small print says it too: LTC ★ EN with a star is foil, LTC • EN with a dot isn't.")
ETCHED = _("Etched foil has a fine metallic grain, mostly on the frame, that feels slightly rough and hardly mirrors.")
COLORS = {"W": "White", "U": "Blue", "B": "Black", "R": "Red", "G": "Green"}
WORK = "oracle:"  # starts the source_id of a card whose printing nobody picked yet


class Scryfall(Plugin):
    """Magic cards. A search gives each card once, and its printings are the editions to pick from."""

    key, name, kinds, only = "scryfall", "Scryfall", ("cards",), "Magic: The Gathering"
    about = _("Magic cards, with every printing.")
    rank = 10
    PAGES_OF_A_SET = 10
    foil_marked_since = 2014
    together = prices_together = 75
    price_days = 1
    prices_own = True

    @classmethod
    def _get(cls, path: str, **params) -> dict:
        headers = {"Accept": "application/json;q=0.9,*/*;q=0.8"}
        address = f"https://api.scryfall.com/{path}"
        return read_json(cls.name, fetch(cls.name, address, params, headers, pace=1))

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        name, number = card_words(words)
        # In quotes, since "or" and "not" mean something there.
        asked = [f'name:"{word}"' for word in terms(name)]
        if number:
            asked += [f'number:"{word}"' for word in terms(number)[:1]]
        if words.publisher:
            if not (sets := cls._sets(words.publisher)):
                return []
            asked.append(f"({' or '.join(f'set:{code}' for code in sets)})")
        if not asked:
            return []
        printings = bool(number or words.publisher)
        found = cls._cards(asked, "prints" if printings else "cards", (page - 1) * PAGE, name)
        return [cls._card(card, printing=printings) for card in found]

    @classmethod
    def _sets(cls, name: str) -> list[str]:
        """The codes of the sets called that, or with that code."""
        wanted, sets = name.casefold().strip(), cls._get("sets").get("data", [])
        known = [s["code"] for s in sets if wanted in (s["code"], s["name"].casefold())]
        return known or [s["code"] for s in sets if wanted in s["name"].casefold()][:20]

    @classmethod
    def _cards(cls, asked: list[str], unique: str, start: int, name: str) -> list[dict]:
        """One of our pages. Theirs hold more, and don't end where ours do. Cards called just *name* come first."""
        number, skip = divmod(start, ITS_PAGE)
        # Without the cards that only exist on a screen.
        params = {"q": " ".join([*asked, "game:paper"]), "unique": unique, "order": "name"}
        answer = cls._get("cards/search", **params, page=number + 1)
        theirs = sorted(answer.get("data", []), key=lambda card: card["name"].casefold() != name.casefold())
        found = theirs[skip : skip + PAGE]
        if len(found) < PAGE and answer.get("has_more"):
            more = cls._get("cards/search", **params, page=number + 2)
            found += more.get("data", [])[: PAGE - len(found)]
        return found

    @classmethod
    def whole_series(cls, name: str, things: list[Candidate], kind: str) -> WholeSeries | None:
        its_set = next((s for s in cls._get("sets").get("data", []) if s["name"].casefold() == name.casefold()), None)
        if not its_set or its_set.get("digital"):
            return None
        asked, cards = {"q": f"set:{its_set['code']} game:paper", "unique": "prints", "order": "set"}, []
        for page in range(1, cls.PAGES_OF_A_SET + 1):
            answer = cls._get("cards/search", **asked, page=page)
            cards += answer.get("data", [])
            if not answer.get("has_more"):
                break
        printed = its_set.get("printed_size")
        members = [
            Member(
                one.title, one.source_id, one.series_number, date=card.get("released_at") or "",
                beside=beyond(one.series_number, printed), cover_url=one.cover_url, source_url=one.source_url,
            )
            for card in cards if (one := cls._card(card, printing=True))
        ]  # fmt: skip
        return WholeSeries(its_set["name"], members, source_url=f"https://scryfall.com/sets/{its_set['code']}")

    @classmethod
    def has_editions(cls, found: Candidate) -> bool:
        return found.source_id.startswith(WORK)

    @classmethod
    def editions(cls, work: Candidate) -> tuple[list[Candidate], int]:
        asked = {"q": f"oracleid:{work.source_id.removeprefix(WORK)} game:paper", "unique": "prints"}
        found, total = [], 0
        for page in (1, 2, 3):
            answer = cls._get("cards/search", **asked, order="released", page=page)
            found += answer.get("data", [])
            total = answer.get("total_cards") or total
            if not answer.get("has_more"):
                break
        return [cls._card(card, printing=True) for card in found], total

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        if source_id.startswith(WORK):
            asked = f"oracleid:{source_id.removeprefix(WORK)}"
            card = next(iter(cls._get("cards/search", q=asked, unique="cards").get("data", [])), None)
            return cls._card(card, printing=False) if card else None
        card = cls._get(f"cards/{quote(source_id)}")
        return cls._card(card, printing=True) if card.get("id") else None

    @classmethod
    def _together(cls, source_ids: list[str], **how) -> list[dict]:
        body = json.dumps({"identifiers": [{"id": source_id} for source_id in source_ids[: cls.together]]}).encode()
        headers = {"Accept": "application/json;q=0.9,*/*;q=0.8", "Content-Type": "application/json"}
        address = "https://api.scryfall.com/cards/collection"
        answer = read_json(cls.name, fetch(cls.name, address, headers=headers, pace=1, body=body, **how))
        return answer.get("data", [])

    @classmethod
    def by_ids(cls, source_ids: list[str], kind: str) -> list[Candidate]:
        return [cls._card(card, printing=True) for card in cls._together(source_ids)]

    @staticmethod
    def set_of(found: Candidate) -> str:
        """The code of its set, from an address such as https://scryfall.com/card/lea/161/lightning-bolt."""
        its = re.match(r"https://scryfall\.com/card/(\w+)/", found.source_url)
        return its[1] if its and not found.source_id.startswith(WORK) else ""

    def scan_of(self, source_id: str, side: int, picture: str) -> str:
        its = f"{'back' if side else 'front'}/{source_id[0]}/{source_id[1]}/{source_id}"
        return f"https://cards.scryfall.io/small/{its}.jpg"

    def look_alikes(self, found: Candidate) -> list[list[Candidate]]:
        if self.set_of(found) not in BLACK | WHITE:
            return []
        sets = " or ".join(f"set:{code}" for code in BLACK | WHITE)
        name = found.title.replace('"', "")
        answer = self._get("cards/search", q=f'!"{name}" ({sets})', unique="prints", order="released")
        cards = answer.get("data", [])
        # A land has several pictures in each set, and only those with the same one look alike.
        picture = next((card.get("illustration_id") for card in cards if card["id"] == found.source_id), None)
        printed = {}
        for card in cards:
            if not picture or card.get("illustration_id") in (picture, None):
                printed.setdefault(card.get("set"), []).append(self._card(card, printing=True))
        return [[one for code in sets for one in printed.get(code, ())] for sets in (BLACK, WHITE)]

    def how_to_tell(self, found: Candidate) -> str:
        return (BLACK | WHITE).get(self.set_of(found), "")

    def how_to_tell_finish(self, found: Candidate) -> str:
        hints = [FOIL if "Foil" in found.finishes else "", ETCHED if "Etched foil" in found.finishes else "", MARK]
        return " ".join(str(hint) for hint in hints if hint)

    def _has_price(self, thing: Thing) -> bool:
        return thing.source == self.key and not thing.source_id.startswith(WORK) and as_priced(thing)

    def worth(self, thing: Thing, currency: str) -> Worth | None:
        if not self._has_price(thing):
            return None
        return self._price(self._get(f"cards/{quote(thing.source_id)}"), thing, currency)

    def worths(self, things: list[Thing], currency: str) -> list[Worth | None]:
        asked = list(dict.fromkeys(thing.source_id for thing in things if self._has_price(thing)))
        cards = {card["id"]: card for card in self._together(asked, keep=0)} if asked else {}
        return [
            self._price(cards.get(thing.source_id) or {}, thing, currency) if self._has_price(thing) else None
            for thing in things
        ]

    def price_page(self, thing: Thing, currency: str) -> str:
        return at_tcgplayer("magic", thing.title, thing.series)

    @staticmethod
    def _shop(card: dict, name: str, money: str) -> str:
        """Its page at the market that the price is from."""
        if money == "eur":
            number = card.get("cardmarket_id")
            return f"https://www.cardmarket.com/en/Magic/Products?idProduct={number}" if number else ""
        number = (name == "Etched foil" and card.get("tcgplayer_etched_id")) or card.get("tcgplayer_id")
        return f"https://www.tcgplayer.com/product/{number}" if number else ""

    @classmethod
    def _price(cls, card: dict, thing: Thing, currency: str) -> Worth | None:
        prices, finish = card.get("prices") or {}, thing.data.get("finish")
        # Without a word on the finish, the plainest it was printed in.
        for name in [finish] if finish else PRICES:
            for money in ("eur", "usd") if currency == "EUR" else ("usd", "eur"):
                if name in PRICES and (price := prices.get(money + PRICES[name])):
                    url = cls._shop(card, name, money) or (card.get("scryfall_uri") or "").partition("?")[0]
                    return Worth(Decimal(price), money.upper(), name, url)
        return None

    @staticmethod
    def _colors(card: dict) -> list[str]:
        """All colors on it, also those in its text, since that is what decides which Commander decks it can be in."""
        said = card.get("color_identity")
        return [COLORS[one] for one in COLORS if one in said] or ["Colorless"] if isinstance(said, list) else []

    @classmethod
    def _card(cls, card: dict, *, printing: bool) -> Candidate:
        faces = card.get("card_faces") or [{}]
        pictures = card.get("image_uris") or faces[0].get("image_uris") or {}
        oracle = card.get("oracle_id") or faces[0].get("oracle_id") or ""
        rules = card.get("oracle_text") or "\n\n".join(face.get("oracle_text") or "" for face in faces).strip()
        found = Candidate(
            title=card["name"],
            maker=cls.only,
            data={
                "kind": card.get("type_line") or faces[0].get("type_line") or "",
                "colors": cls._colors(card),
                "rules": rules,
            },
            cover_url=pictures.get("normal") or "",
            cover_full=pictures.get("large") or "",
            source=cls.key,
            source_id=f"{WORK}{oracle}" if oracle else card["id"],
            source_url=(card.get("scryfall_uri") or "").partition("?")[0],
        )
        if printing or not oracle:
            finishes = [FINISHES[one] for one in card.get("finishes") or [] if one in FINISHES]
            found.source_id, found.year = card["id"], year(card.get("released_at"))
            found.series, found.series_number = card.get("set_name", ""), card.get("collector_number", "")
            found.data |= {
                "release": f"{found.series} {found.series_number}",  # only shown among the results
                "rarity": (card.get("rarity") or "").capitalize(),
                "artist": card.get("artist") or "",
                "language": "English" if card.get("lang") == "en" else "",
                "finish": finishes[0] if len(finishes) == 1 else "",
            }
            found.finishes = finishes if len(finishes) > 1 else []
        return found
