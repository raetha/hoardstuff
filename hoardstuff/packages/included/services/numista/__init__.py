import re
from decimal import Decimal

from hoardstuff.plugins import (
    LookupKey,
    Plugin,
    Thing,
    Worth,
    fetch,
    read_json,
)
from hoardstuff.plugins import gettext_lazy as _

GRADES = {
    "Good": "g", "Very good": "vg", "Fine": "f", "Very fine": "vf", "Extremely fine": "xf",
    "About uncirculated": "au", "Uncirculated": "unc",
}  # fmt: skip


class Numista(Plugin):
    """What coins are worth. Its licence lets one person keep what it says for a private project, not shared with
    others, so nothing but the price is taken from it."""

    key, name, kinds = "numista", "Numista", ("coins",)
    about = _("What coins are worth in the grade they are in.")
    rank = 20
    price_days = 30  # a coin can take two of the 2,000 requests a month, and a catalogue's values change slowly
    lookup_key = LookupKey(
        _("What your coins are worth, for those with their Numista number, year and grade filled in. "
        "Free for a private collection. Only you see the prices."),
        "https://raetha.github.io/hoardstuff/guide/keys.html#numista", personal=True,
    )  # fmt: skip

    @staticmethod
    def _number(thing: Thing) -> str:
        said = str(thing.data.get("numista") or "")
        found = re.fullmatch(r"\s*(?:N\s*#\s*)?(\d+)\s*", said, re.IGNORECASE | re.ASCII)
        return found[1] if found else ""

    def price_page(self, thing: Thing, currency: str) -> str:
        number = self._number(thing)
        return f"https://en.numista.com/catalogue/pieces{number}.html" if number else ""

    def worth(self, thing: Thing, currency: str) -> Worth | None:
        number = self._number(thing)
        grade = thing.data.get("grade")
        if not number or grade not in GRADES:
            return None
        coin = f"types/{number}/issues"
        issue = self._issue(self._ask(coin, list), thing)
        if not issue:
            return None
        found = self._ask(f"{coin}/{issue}/prices", dict, currency=currency)
        price = next((p.get("price") for p in found.get("prices") or [] if p.get("grade") == GRADES[grade]), None)
        if not price:
            return None
        return Worth(
            Decimal(str(price)), found.get("currency") or currency, grade, self.price_page(thing, currency)
        )  # fmt: skip

    @staticmethod
    def _issue(issues: list[dict], thing: Thing) -> int | None:
        """The one of that year and mint. When there are several, nobody can tell which it is."""
        if len(issues) > 1:
            issues = [i for i in issues if thing.year and thing.year in (i.get("gregorian_year"), i.get("year"))]
        mint = str(thing.data.get("mint_mark") or "").strip().casefold()
        if len(issues) > 1:
            issues = [i for i in issues if str(i.get("mint_letter") or "").casefold() == mint]
        return issues[0].get("id") if len(issues) == 1 else None

    def _ask(self, what: str, kind: type, **params):
        headers = {"Numista-API-Key": self.lookup_login()[1]}
        return read_json(self.name, fetch(self.name, f"https://api.numista.com/v3/{what}", params, headers, 1), kind)
