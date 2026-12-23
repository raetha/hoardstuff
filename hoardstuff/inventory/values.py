"""What things are worth now.

Someone's own value counts first (Item.value). Without one it is the market price, which a job asks a plugin for
from time to time and keeps in a MarketPrice. Both are private in the way of private.py. Some services let only
the person whose key it is see their prices, so those are kept for that person alone."""

import logging
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.db.models import F, Q
from django.utils import timezone
from django.utils.translation import gettext as _

from hoardstuff import connections, jobs, lookup, siteconfig
from hoardstuff.connections.models import Connection
from hoardstuff.plugins.looking import Thing, Worth

from . import private, rates
from .models import Collection, Item, MarketPrice

log = logging.getLogger(__name__)
AT_A_TIME = 40
MANY = 500  # from so many things on, they are asked for by collection
REST = 6 * 60 * 60  # seconds to leave a service alone after it had too many requests
MOST = Decimal(10**8)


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
    return [plugin for plugin in _plugins() if item.collection.type.lookup in plugin.kinds and plugin.ready()]


def can_ask(item, user) -> bool:
    """Whether this person can have its market price looked up. The keys are its owner's, so a price that only
    they may see is no use to anyone else."""
    if not rates.ours():
        return False
    asker = _asker(item)
    with connections.asking_as(asker):
        return any(asker == user or not _personal(plugin) for plugin in _sources(item))


def _worth(plugin, thing: Thing, currency: str) -> Worth | None:
    """What it says, in our currency."""
    try:
        found = plugin.worth(thing, currency)
    except lookup.SourceError:
        raise
    except Exception as exc:
        log.exception("%s failed", plugin.name)
        raise lookup.SourceError(_("%(name)s sent something that can't be read.") % {"name": plugin.name}) from exc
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


def ask(item) -> MarketPrice:
    """Asks what one copy sells for, and keeps the answer.

    Raises lookup.SourceError when no service had a price and one of them couldn't answer."""
    currency, asker, started, problem = rates.ours(), _asker(item), timezone.now(), None
    thing = Thing(
        item.title, item.collection.type.lookup, item.source, item.source_id, item.identifier, item.maker, item.year,
        item.condition, dict(item.data),
    )  # fmt: skip
    kept = {"amount": None, "source": "", "about": "", "url": "", "holder": None}
    with connections.asking_as(asker):
        for plugin in _sources(item):
            holder = asker if _personal(plugin) else None
            resting = f"prices-rest:{plugin.key}:{holder.pk if holder else ''}"
            if cache.get(resting):
                problem = lookup.SourceError(
                    _("%(name)s has had too many requests for now. Try again later.") % {"name": plugin.name}, 429
                )
                continue
            try:
                found = _worth(plugin, thing, currency)
            except lookup.SourceError as exc:
                problem = exc
                if exc.status == 429:
                    cache.set(resting, 1, REST)
                continue
            if found:
                kept = {
                    "amount": found.amount, "source": plugin.key, "about": found.about[:200], "holder": holder,
                    "url": found.url if found.url.startswith("https://") and len(found.url) <= 500 else "",
                }  # fmt: skip
                break
    if kept["amount"] is None and problem:
        raise problem
    # Asked when it started, so that a change made in the meantime is noticed.
    kept |= {"currency": currency, "asked_at": started, "retry_at": None}
    return MarketPrice.objects.update_or_create(item=item, defaults=kept)[0]


def _try_later(item, now) -> None:
    """After a failure. What was known stays."""
    later = {"retry_at": now + timedelta(days=1)}
    first = {**later, "currency": rates.ours(), "asked_at": now}
    MarketPrice.objects.update_or_create(item=item, defaults=later, create_defaults=first)


def period() -> timedelta | None:
    """How old a market price may get. None is never asking."""
    days = siteconfig.get("price_days")
    days = int(days) if days.isdecimal() else 7
    return timedelta(days=min(days, 3650)) if days else None


def _priced() -> Q:
    """Things that some service may have a price for."""
    found = Q(pk__in=[])
    for plugin in _plugins():
        fits = Q(collection__type__lookup__in=plugin.kinds)
        if _personal(plugin) and plugin.lookup_key.needed:
            holders = list(
                Connection.objects.filter(service=plugin.key, user__isnull=False).values_list("user", flat=True)
            )
            fits &= Q(owner__in=holders) | Q(owner=None, collection__owner__in=holders)
        found |= fits
    return found


def due(age: timedelta, now):
    """The things to ask about: never asked, asked long ago, or changed since. Nothing that was removed."""
    old = Q(market_price__asked_at__lt=now - age) | Q(market_price__asked_at__lt=F("changed_at"))
    old |= ~Q(market_price__currency=rates.ours())
    waiting = Q(market_price__retry_at__gt=now)
    found = Item.objects.filter(_priced(), collection__binned_at=None)
    found = found.filter(Q(market_price=None) | old).exclude(waiting)
    return found.order_by(F("market_price__asked_at").asc(nulls_first=True), "pk")


@jobs.every(minutes=5)
def refresh_prices() -> None:
    """A few things each time, those never asked about first."""
    age, now = period(), timezone.now()
    if age is None or not rates.ours():
        return
    items = list(due(age, now).select_related("owner")[:AT_A_TIME])
    shelves = Collection.objects.select_related("type", "owner").in_bulk({item.collection_id for item in items})
    for item in items:
        item.collection = shelves[item.collection_id]
        try:
            ask(item)
        except lookup.SourceError as exc:
            log.info("no price: %s", exc)
            _try_later(item, now)
        except Exception:  # one thing that can't be priced doesn't keep the rest waiting
            log.exception("%s could not be priced", item.pk)
            _try_later(item, now)


def key_changed(service: str, holder) -> None:
    """After someone saved or forgot a key. What it gave goes, since services want that once someone leaves, and
    with a new key everything that had no price is asked about again."""
    if holder is None or service not in {plugin.key for plugin in _plugins()}:
        return
    MarketPrice.objects.filter(source=service, holder=holder).delete()
    theirs = Item.everything.filter(Q(owner=holder) | Q(owner=None, collection__owner=holder))
    MarketPrice.objects.filter(item__in=theirs, amount=None).delete()
