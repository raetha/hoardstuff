"""What things are worth now.

Someone's own value counts first (Item.value). Without one it is the market price, which a job asks a plugin for
from time to time and keeps in a MarketPrice. Both are private in the way of private.py. Some services let only
the person whose key it is see their prices, so those are kept for that person alone."""

import logging
from dataclasses import astuple
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from urllib.parse import urlsplit

from django.core.cache import cache
from django.db.models import F, Q
from django.utils import timezone
from django.utils.translation import gettext as _

from hoardstuff import connections, jobs, lookup, siteconfig
from hoardstuff.connections.models import Connection
from hoardstuff.lookup import doubt
from hoardstuff.plugins.looking import Thing, Worth

from . import private, rates
from .access import for_a_job
from .models import Item, MarketPrice

log = logging.getLogger(__name__)
AT_A_TIME = 40
TOGETHER = 10  # requests in a row to a service that takes many things in each
NOTHING = {
    "amount": None, "source": "", "about": "", "url": "", "holder": None, "found_at": None, "found_for": "",
}  # fmt: skip
COMING = timedelta(minutes=1)  # how long a page expects the price of something that was just added
MANY = 500  # from so many things on, they are asked for by collection
REST = 6 * 60 * 60  # seconds to leave a service alone after it had too many requests
MOST = Decimal(10**8)
NEVER = datetime(2000, 1, 1, tzinfo=UTC)  # when a thing was asked about that no service answered on yet
CHANGED = Q(market_price__asked_at__lt=F("changed_at"))


def tell(user, *items) -> None:
    """Gives things their market price, as far as this person may know it. Call it after private.withhold()."""
    if not items or not (currency := rates.ours()):
        return
    by_number = {item.pk: item for item in items}
    found = MarketPrice.objects.filter(currency=currency, amount__isnull=False)
    found = found.filter(Q(holder=None) | Q(holder=user))
    if len(items) > MANY:
        found = found.filter(item__collection__in={item.collection_id for item in items})
    else:
        found = found.filter(item__in=by_number)
    for price in found:
        item = by_number.get(price.item_id)
        if item and not item.withheld and private.knows(item, user):
            item.market = price


# ---- asking


def _plugins() -> list:
    from hoardstuff.plugins.loading import loaded  # they import from this package

    return sorted((p for p in loaded().plugins.values() if p.can("worth")), key=lambda p: p.rank)


def _personal(plugin) -> bool:
    return bool(plugin.lookup_key and plugin.lookup_key.personal)


def _asker(item):
    """Whose keys to use: those of whoever has the thing, or of the collection's owner for what is everyone's."""
    return item.belongs_to or item.collection.owner


def _sources(item) -> list:
    """Those that can be asked about this thing, for whoever is asking."""
    return [
        plugin for plugin in _plugins()
        if item.collection.type.lookup in plugin.kinds
        and (not plugin.prices_own or item.source == plugin.key)
        and plugin.ready()
    ]  # fmt: skip


def _thing(item) -> Thing:
    return Thing(
        item.title, item.collection.type.lookup, item.source, item.source_id, item.identifier, item.maker, item.year,
        item.condition, dict(item.data), item.series, item.series_number,
    )  # fmt: skip


def _digest(thing: Thing) -> str:
    """Tells whether a thing is still like it was when a price was found: another grade is worth something else."""
    return sha256(repr([*astuple(thing)[:-3], sorted(thing.data.items()), *astuple(thing)[-2:]]).encode()).hexdigest()


def page_of(item) -> dict:
    """Where people can see today's price for themselves, as an address and the name of the site. That works too when
    there is no key, or a service has had enough questions for today."""
    url, thing = item.market.url if item.market else "", _thing(item)
    for plugin in _plugins() if not url else []:
        if thing.kind in plugin.kinds and (not plugin.prices_own or thing.source == plugin.key):
            try:
                url = doubt.address(plugin.price_page(thing, rates.ours()), ("https",))
            except Exception:
                log.exception("%s failed", plugin.name)
            if url:
                break
    return {"url": url, "site": urlsplit(url).netloc.removeprefix("www.")} if url else {}


def can_ask(item, user) -> bool:
    """Whether this person can have its market price looked up. The keys are its owner's, so a price that only
    they may see is no use to anyone else."""
    if not rates.ours():
        return False
    asker = _asker(item)
    with connections.asking_as(asker):
        return any(asker == user or not _personal(plugin) for plugin in _sources(item))


def _said(plugin, things: list[Thing], currency: str, *, together: bool = False) -> list[Worth | None]:
    """What it says each of them is worth."""
    try:
        found = plugin.worths(things, currency) if together else [plugin.worth(one, currency) for one in things]
        return doubt.worths(found, len(things))
    except lookup.SourceError:
        raise
    except Exception as exc:
        log.exception("%s failed", plugin.name)
        raise lookup.SourceError(_("%(name)s sent something that can't be read.") % {"name": plugin.name}) from exc


def _in_ours(found: Worth | None, currency: str) -> Worth | None:
    """That in our currency."""
    if found is None or not 0 < found.amount < MOST:
        return None
    amount = rates.convert(found.amount, found.currency, currency).quantize(Decimal("0.01"))
    about = found.about
    if found.currency != currency:
        about = (
            _("%(about)s, converted from %(currency)s") % {"about": about, "currency": found.currency}
            if about
            else _("Converted from %(currency)s") % {"currency": found.currency}
        )
    return Worth(amount, currency, about, found.url) if amount < MOST else None


def _resting(plugin, holder) -> str:
    """What notes that a service has had enough of us, or of the one whose key it is."""
    return f"prices-rest:{plugin.key}:{holder.pk if holder else ''}"


def ask(item, said: dict[str, Worth | None] | None = None, started=None) -> MarketPrice:
    """Asks what one copy sells for, and keeps the answer. *said* is what services told already, by their key, when
    they were asked at *started*.

    Without a new price, the last one stays with its date, unless the thing changed since. Raises lookup.SourceError
    when no service had a price and one of them couldn't answer."""
    currency, asker, problem, said = rates.ours(), _asker(item), None, said or {}
    started = started or timezone.now()
    now_like = _digest(_thing(item))
    kept = {**NOTHING, "found_for": now_like}
    with connections.asking_as(asker):
        for plugin in _sources(item):
            holder = asker if _personal(plugin) else None
            resting = _resting(plugin, holder)
            if plugin.key not in said and cache.get(resting):
                problem = lookup.SourceError(
                    _("%(name)s has had too many requests for now. Try again later.") % {"name": plugin.name}, 429
                )
                continue
            try:
                found = said[plugin.key] if plugin.key in said else _said(plugin, [_thing(item)], currency)[0]
                found = _in_ours(found, currency)
            except lookup.SourceError as exc:
                problem = exc
                if exc.status == 429:
                    cache.set(resting, 1, REST)
                continue
            if found:
                kept = {
                    "amount": found.amount, "source": plugin.key, "about": found.about[:200], "holder": holder,
                    "url": found.url if found.url.startswith("https://") and len(found.url) <= 500 else "",
                    "found_at": started, "found_for": now_like,
                }  # fmt: skip
                break
    if kept["amount"] is None and problem:
        raise problem
    # Asked when it started, so that a change made in the meantime is noticed.
    before = MarketPrice.objects.filter(item=item).first()
    if kept["amount"] is None and before and before.currency == currency and _still_counts(before, item):
        kept = {}
    kept |= {"currency": currency, "asked_at": started, "retry_at": None}
    return MarketPrice.objects.update_or_create(item=item, defaults=kept)[0]


def _still_counts(price: MarketPrice, item) -> bool:
    """Whether a price is still about this thing, and from someone's key who may ask about it."""
    if price.amount is None or price.holder not in (None, _asker(item)):
        return False
    # Those from before this was kept have no digest.
    return price.found_for == _digest(_thing(item)) if price.found_for else price.asked_at >= item.changed_at


def _try_later(item, now, status: int = 0) -> None:
    """After a failure. What was known stays, if the thing is still the same. What never had an answer is tried again
    sooner, and what a service had no more room for as soon as it is asked again."""
    before = MarketPrice.objects.filter(item=item).first()
    wait = timedelta(seconds=REST) if status == 429 else timedelta(days=1) if before else timedelta(hours=1)
    later = {"retry_at": now + wait}
    if before and before.amount is not None and not _still_counts(before, item):
        later |= NOTHING
    first = {"retry_at": later["retry_at"], "currency": rates.ours(), "asked_at": NEVER}
    MarketPrice.objects.update_or_create(item=item, defaults=later, create_defaults=first)


def _old(now) -> Q:
    """Things that some service may have a price for, and that it is time to ask it about."""
    found, other_money = Q(pk__in=[]), ~Q(market_price__currency=rates.ours())
    for plugin in _plugins():
        age = siteconfig.days("price_days", plugin.price_days)
        if age is None or cache.get(_resting(plugin, None)):  # nobody is ever asked, or not now
            continue
        fits = Q(collection__type__lookup__in=plugin.kinds)
        fits &= Q(market_price=None) | Q(market_price__asked_at__lt=now - age) | CHANGED | other_money
        if plugin.prices_own:
            fits &= Q(source=plugin.key)
        if _personal(plugin) and plugin.lookup_key.needed:
            holders = list(
                Connection.objects.filter(service=plugin.key, user__isnull=False).values_list("user", flat=True)
            )
            holders = [pk for pk in holders if not cache.get(f"prices-rest:{plugin.key}:{pk}")]
            fits &= Q(owner__in=holders) | Q(owner=None, collection__owner__in=holders)
        found |= fits
    return found


def due(now):
    """The things to ask about: never asked, asked long ago, or changed since, with the oldest answer first. Nothing
    that was removed."""
    found = Item.objects.filter(_old(now), collection__binned_at=None).exclude(market_price__retry_at__gt=now)
    return found.order_by(F("market_price__asked_at").asc(nulls_first=True), "pk")


def _ask_quietly(item, now, said=None) -> None:
    try:
        ask(item, said, now)
    except lookup.SourceError as exc:
        log.info("no price: %s", exc)
        _try_later(item, now, exc.status)
    except Exception:  # one thing that can't be priced doesn't keep the rest waiting
        log.exception("%s could not be priced", item.pk)
        _try_later(item, now)


def _ask_together(plugin, items: list) -> bool:
    """One request about all of these. False when it couldn't answer."""
    now = timezone.now()
    try:
        said = _said(plugin, [_thing(item) for item in items], rates.ours(), together=True)
    except lookup.SourceError as exc:
        log.info("no prices: %s", exc)
        if exc.status == 429:
            cache.set(_resting(plugin, None), 1, REST)
        for item in items:
            _try_later(item, now, exc.status)
        return False
    for item, worth in zip(items, said, strict=True):
        _ask_quietly(item, now, {plugin.key: worth})
    return True


@jobs.every(minutes=5)
def refresh_prices() -> None:
    """A few things each time, those never asked about first. Many more where one request is about many."""
    if not rates.ours():
        return
    now = timezone.now()
    many = [plugin for plugin in _plugins() if plugin.prices_together and plugin.prices_own and not _personal(plugin)]
    for plugin in many:
        if not plugin.ready():
            continue
        size = plugin.prices_together
        waiting = due(now).filter(source=plugin.key, collection__type__lookup__in=plugin.kinds)
        items = for_a_job(waiting.select_related("owner")[: size * TOGETHER])
        for start in range(0, len(items), size):
            if not _ask_together(plugin, items[start : start + size]):
                break
    rest = due(now).exclude(source__in=[plugin.key for plugin in many])
    for item in for_a_job(rest.select_related("owner")[:AT_A_TIME]):
        _ask_quietly(item, timezone.now())


def ask_if_due(pk: int) -> None:
    """Asks about one thing now, if it is time to."""
    if not rates.ours():
        return
    now = timezone.now()
    for item in for_a_job(due(now).filter(pk=pk).select_related("owner")):
        _ask_quietly(item, now)


def soon(item) -> None:
    """For what someone just added or changed: its price comes right after the page. Call it once that is saved. What
    comes in by the hundred waits for the job, which asks about many at once."""
    jobs.soon(ask_if_due, item.pk)


def is_coming(item) -> bool:
    """Whether the first price of something that was just added or changed may be here in a moment."""
    now = timezone.now()
    return item.changed_at > now - COMING and bool(rates.ours()) and due(now).filter(pk=item.pk).exists()


def key_changed(service: str, holder) -> None:
    """After someone saved or forgot a key. What it gave goes, since services want that once someone leaves, and
    with a new key everything that had no price is asked about again."""
    if holder is None or service not in {plugin.key for plugin in _plugins()}:
        return
    MarketPrice.objects.filter(source=service, holder=holder).delete()
    theirs = Item.everything.filter(Q(owner=holder) | Q(owner=None, collection__owner=holder))
    MarketPrice.objects.filter(item__in=theirs, amount=None).delete()
