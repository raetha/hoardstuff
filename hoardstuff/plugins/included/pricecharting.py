import re
from decimal import Decimal
from urllib.parse import urlencode

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, gettext_noop

from hoardstuff.plugins import LookupKey, Plugin, SourceError, Thing, Worth, fetch, read_json

# What someone has: the key of its price there, and what to call that, which is kept in English.
PRICES = {
    "Sealed": ("new-price", "Sealed"),
    "Complete": ("cib-price", gettext_noop("Complete in its box")),
    "Box, no manual": ("loose-price", gettext_noop("Only the game")),
    "Game only": ("loose-price", gettext_noop("Only the game")),
}


def _plain(name: str) -> str:
    return re.sub(r"[\W_]+", "", name.casefold())


class PriceCharting(Plugin):
    """What video games sell for. Its data is for the subscriber's own use, and has to go when they leave."""

    key, name, kinds = "pricecharting", "PriceCharting", ("videogames",)
    about = gettext_lazy("What video games are worth, going by recent sales.")
    rank = 20
    lookup_key = LookupKey(
        gettext_lazy("What your video games are worth. Needs a paid subscription there, and only you see the prices."),
        "https://raetha.github.io/hoardstuff/guide/keys.html#pricecharting", personal=True,
    )  # fmt: skip

    def price_page(self, thing: Thing, currency: str) -> str:
        if thing.data.get("format") == "Digital":
            return ""
        platform = thing.data.get("platform") or ""
        asked = f"{thing.title} {'' if platform == 'Other' else platform.split(' / ')[0]}".strip()
        return "https://www.pricecharting.com/search-products?" + urlencode({"type": "prices", "q": asked})

    def worth(self, thing: Thing, currency: str) -> Worth | None:
        if thing.data.get("format") == "Digital":  # nobody can sell those on
            return None
        found = (self._ask(upc=self._upc(thing.identifier)) if thing.identifier else {}) or self._by_name(thing)
        # Without a word on what is there, the lowest is the safest guess.
        price, about = PRICES.get(thing.data.get("complete"), PRICES["Game only"])
        if not found.get(price):
            return None
        return Worth(
            Decimal(found[price]) / 100, "USD", f"{about}, {found.get('console-name', '')}".strip(" ,"),
            f"https://www.pricecharting.com/game/{found['id']}",
        )  # fmt: skip

    @staticmethod
    def _upc(code: str) -> str:
        return code[1:] if len(code) == 13 and code.startswith("0") else code

    def _by_name(self, thing: Thing) -> dict:
        """Its search always gives something, so the name and the platform have to be the same."""
        platform = thing.data.get("platform")
        if not platform or platform == "Other":
            return {}
        found = self._ask(q=f"{thing.title} {platform}")
        console = _plain(found.get("console-name", ""))
        known = {_plain(name) for name in platform.split(" / ")}
        same = _plain(found.get("product-name", "")) == _plain(thing.title)
        return found if same and console in known else {}

    def _ask(self, **params) -> dict:
        body = fetch(
            self.name, "https://www.pricecharting.com/api/product", {"t": self.lookup_login()[1], **params}, pace=1
        )
        answer = read_json(self.name, body)
        if answer.get("status") == "success":
            return answer
        if re.search(r"token|subscri", str(answer.get("error-message", "")), re.IGNORECASE):
            raise SourceError(_("PriceCharting refused the key. Check it, and whether the subscription still runs."))
        return {}
