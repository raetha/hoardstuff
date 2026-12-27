import re
from decimal import Decimal

from hoardstuff.plugins import (
    LookupKey,
    Plugin,
    SourceError,
    Thing,
    Worth,
    fetch,
    read_json,
)
from hoardstuff.plugins import gettext_lazy as _


class BrickEconomy(Plugin):
    """What LEGO sets sell for. Its terms allow personal use."""

    key, name, kinds = "brickeconomy", "BrickEconomy", ("lego",)
    about = _("What LEGO sets are worth, sealed or opened.")
    rank = 20
    lookup_key = LookupKey(
        _("What your LEGO sets are worth. Needs a premium account there, which can ask about 100 sets a day. "
        "Only you see the prices."),
        "https://raetha.github.io/hoardstuff/guide/keys.html#brickeconomy", personal=True,
    )  # fmt: skip

    @staticmethod
    def _number(thing: Thing) -> str:
        number = str(thing.data.get("set_number") or "").strip()
        if not re.fullmatch(r"[\w.]+(-\d+)?", number, re.ASCII):
            return ""
        return number if "-" in number else f"{number}-1"

    def price_page(self, thing: Thing, currency: str) -> str:
        number = self._number(thing)
        return f"https://www.brickeconomy.com/set/{number}/" if number else ""

    def worth(self, thing: Thing, currency: str) -> Worth | None:
        if not (number := self._number(thing)):
            return None
        try:
            body = fetch(
                self.name, f"https://www.brickeconomy.com/api/v1/set/{number}", {"currency": currency},
                {"x-apikey": self.lookup_login()[1], "Accept": "application/json"}, pace=2,
            )  # fmt: skip
        except SourceError as exc:
            if exc.status == 400:  # that is how it says it doesn't know a set
                return None
            raise
        found = read_json(self.name, body).get("data") or {}
        sealed = thing.data.get("state") == "Sealed"
        amount = found.get("current_value_new" if sealed else "current_value_used")
        if not amount:
            return None
        return Worth(Decimal(str(amount)), found.get("currency") or "USD", "Sealed" if sealed else "Used")
