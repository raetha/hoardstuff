"""Exchange rates, for prices that a service gives in another currency than the server's.

They are the European Central Bank's, which it publishes once a day and lets anyone use."""

import re
from decimal import Decimal

from django.utils.translation import gettext as _

from hoardstuff import siteconfig
from hoardstuff.lookup.http import SourceError, fetch

ADDRESS = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
SYMBOLS = {"$": "USD", "US$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}


def ours() -> str:
    """The server's currency in three letters, or nothing when that isn't clear."""
    said = siteconfig.get("currency_code").strip().upper() or siteconfig.get("currency").strip()
    code = SYMBOLS.get(said, said.upper())
    return code if re.fullmatch(r"[A-Z]{3}", code) else ""


def _per_euro() -> dict[str, Decimal]:
    text = fetch("The European Central Bank", ADDRESS).decode(errors="replace")
    found = re.findall(r"""currency=['"]([A-Z]{3})['"]\s+rate=['"](\d{1,7}(?:\.\d{1,7})?)['"]""", text)
    return {"EUR": Decimal(1)} | {code: Decimal(rate) for code, rate in found}


def convert(amount: Decimal, currency: str, to: str) -> Decimal:
    """The amount in another currency. Raises SourceError when there is no rate for one of the two."""
    if currency == to:
        return amount
    rates = _per_euro()
    if not (rates.get(currency) and rates.get(to)):
        raise SourceError(
            _("There is no exchange rate from %(currency)s to %(to)s.") % {"currency": currency, "to": to}
        )
    return amount / rates[currency] * rates[to]
