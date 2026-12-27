"""Asking the marketplace once a day what is new, and starting HoardStuff again with other packages."""

import logging
import os
import signal
import sys

from hoardstuff import siteconfig
from hoardstuff.jobs import every
from hoardstuff.lookup.http import SourceError
from hoardstuff.packages import installed

from . import arriving, catalog, listing

log = logging.getLogger(__name__)


def can_start_again() -> bool:
    return "gunicorn.arbiter" in sys.modules


def start_again() -> None:
    """Has gunicorn replace its workers, which read the packages anew. A request that is busy is finished first."""
    if can_start_again():
        os.kill(os.getppid(), signal.SIGHUP)


def by_itself(entry) -> bool:
    """Whether an update needs nobody's yes: one without code, that nobody turned off or went back from."""
    return bool(entry.update and entry.on and not entry.held and not entry.holds_code)


@every(minutes=24 * 60)
def look_for_new_versions() -> None:
    if not siteconfig.on(siteconfig.get("marketplace")):
        return
    try:
        listing.get()
    except SourceError as exc:
        log.info("no list from the marketplace: %s", exc)
        return
    came = False
    for entry in catalog.every():
        if by_itself(entry):
            try:
                arriving.from_marketplace(entry.key, entry.update.number)
                log.info("the package %s is now version %s", entry.key, entry.update.number)
                came = True
            except (arriving.Refused, SourceError) as exc:
                log.warning("the package %s wasn't updated: %s", entry.key, exc)
    if came:
        installed.tidy()
        start_again()
