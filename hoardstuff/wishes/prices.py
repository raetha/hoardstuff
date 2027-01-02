"""Keeps the prices beside shop links current, for shops whose pages say them."""

import logging
from datetime import timedelta

from django.utils import timezone

from hoardstuff import jobs

from . import pages
from .models import WishLink

log = logging.getLogger(__name__)
EVERY = timedelta(days=3)
STALE = timedelta(days=30)  # a price nobody could confirm for this long is taken away
AT_A_TIME = 20


def look(link: WishLink) -> pages.Page | None:
    """Asks a shop's page for its price. None when it can't be read. One that someone typed stays."""
    link.asked_at = timezone.now()
    try:
        page = pages.ask(link.url)
    except pages.Unreadable:
        page = None
    if page:
        link.shop = link.shop or page.shop
        if page.price is not None and (link.currency or link.price is None):
            link.price, link.currency, link.priced_at = page.price, page.currency, link.asked_at
    if link.currency and link.priced_at and link.asked_at - link.priced_at > STALE:
        link.price, link.currency, link.priced_at = None, "", None
    return page


@jobs.every(minutes=60, of="wish-lists")
def refresh_prices() -> None:
    due = WishLink.objects.exclude(currency="").filter(
        wish__got_at=None,
        wish__dropped_at=None,
        wish__list__owner__is_active=True,
        asked_at__lt=timezone.now() - EVERY,
    )
    for link in due.order_by("asked_at", "pk")[:AT_A_TIME]:
        try:
            look(link)
        except Exception:  # one page that can't be read doesn't keep the rest waiting
            log.exception("the price of link %s could not be read", link.pk)
        # Not save(): its owner may have taken it away meanwhile, or typed another address.
        fields = {name: getattr(link, name) for name in ("shop", "price", "currency", "priced_at", "asked_at")}
        WishLink.objects.filter(pk=link.pk, url=link.url).exclude(currency="").update(**fields)
