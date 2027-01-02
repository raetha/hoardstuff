"""Features that are part of HoardStuff's own code, and can be turned off in the marketplace all the same: loans, wish
lists and lists.

Each app describes its own in `extra.py`. What a feature does elsewhere, on the page of a thing for example, asks
`is_on`. Its own pages need nothing: ExtrasMiddleware closes them. Off only hides: no row is changed, and exports,
backups and deleting an account still cover what is there.

Which are on is a setting in the database, not a file as for packages, since this code is loaded either way. So it
counts at once, without a new start."""

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache, cached_property
from importlib import import_module
from pathlib import Path

from hoardstuff import packages, siteconfig

APPS = {"lists": "hoardstuff.lists", "wish-lists": "hoardstuff.wishes", "loans": "hoardstuff.lending"}


@dataclass(frozen=True)
class Extra:
    """A feature, as the marketplace, the menu and the jobs know it. Every text is lazy."""

    key: str  # also the name of its setting, with an underscore for each dash
    name: str
    about: str
    when_off: str  # what turning it off does
    is_off: str  # what someone reads who still opens one of its pages
    menu: str  # what the menu at the top calls it
    page: str  # the name of the address that leads to
    pages: frozenset[str]  # those of the pages that belong to it there
    kept: Callable[[object], list[str]] = field(hash=False)  # what is there now, in words, for this administrator
    clear: Callable[[], None] = field(hash=False)  # deletes all of it, for when nobody wants it any more

    @cached_property
    def icon(self) -> packages.icons.Icon:
        return packages.icons.read(Path(__file__).parent / "icons" / self.key)

    @property
    def option(self) -> siteconfig.Option:
        return option_of(self.key)

    @property
    def is_on(self) -> bool:
        return is_on(self.key)

    @property
    def pinned(self) -> bool:
        """Whether the container's configuration decides it."""
        return bool(self.option.pinned)


def option_of(key: str) -> siteconfig.Option:
    return siteconfig.OPTIONS[key.replace("-", "_")]


@cache
def every() -> dict[str, Extra]:
    """By name, in the order of the menu."""
    return {key: import_module(f"{app}.extra").EXTRA for key, app in APPS.items()}


def is_on(key: str) -> bool:
    """Whether this server has a feature: one of these, or that of a plugin."""
    return siteconfig.enabled(option_of(key).key) if key in APPS else key in packages.PLUGINS


def turn(key: str, on: bool) -> None:
    if not option_of(key).pinned and is_on(key) != on:
        siteconfig.save(option_of(key).key, "true" if on else "")


def of_view(view) -> str:
    """Which feature a page belongs to, or nothing."""
    return next((key for key, app in APPS.items() if view.__module__.startswith(f"{app}.")), "")
