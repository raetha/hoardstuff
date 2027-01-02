"""What plugins add to HoardStuff's own pages: a part on the page of a thing, and one on the home page.

HoardStuff decides who gets to see it. A plugin is only asked about things that the person who looks can see, and never
for a public page. What it says is left out when it fails, so that the page stays whole."""

from dataclasses import dataclass
from math import isfinite

from django.utils.functional import Promise

from hoardstuff.inventory.wording import said

from . import running
from .around import Around
from .here import Thing
from .shown import Shown

MARK = "plugin-"  # before the name of a plugin in the order of someone's home page
DEEPEST = 6  # lists and dicts inside each other


@dataclass
class Part:
    plugin: running.Installed
    title: str
    html: str


def _that(shows: str) -> list[running.Installed]:
    return [one for _key, one in sorted(running.loaded().items()) if shows in one.spec.get("shows", ())]


def _plain(value, deep: int = 0):
    """What a plugin says of itself for other programs, as JSON can have it. ValueError for anything else."""
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, str | Promise):
        return str(value)
    if isinstance(value, float) and isfinite(value):
        return value
    if deep < DEEPEST and isinstance(value, list | tuple):
        return [_plain(one, deep + 1) for one in value]
    if deep < DEEPEST and isinstance(value, dict) and all(isinstance(name, str) for name in value):
        return {name: _plain(one, deep + 1) for name, one in value.items()}
    raise ValueError("“data” has something in it that isn't a text, a number, yes or no, a list or a dict")  # not shown


def _about(request, installed: running.Installed, items: list) -> tuple[Around, dict[int, Shown]]:
    """What one plugin shows on the pages of these things, by the number of each. They are all asked about at once, so
    that many take no longer than one."""
    around = Around(request, installed)
    fits = [item for item in items if installed.key in item.collection.type.plugins]
    found = installed.feature.on_things(around, [Thing(item, around) for item in fits]) if fits else {}
    numbers = {item.pk for item in fits}
    return around, {n: shown for n, shown in found.items() if n in numbers and isinstance(shown, Shown)}


# ---- the page of a thing


def _of_item(request, installed, item) -> Part | None:
    around, found = _about(request, installed, [item])
    if not (shown := found.get(item.pk)):
        return None
    return Part(installed, str(shown.title) or said(installed.spec["name"]), installed.render(around, shown))


def of_item(request, item) -> list[Part]:
    """What plugins show about a thing. Whoever asks has made sure that this person may see it."""
    found = [running.safely(one.key, None, _of_item, request, one, item) for one in _that("things")]
    return [part for part in found if part]


def data_of(request, items) -> dict[int, dict[str, dict]]:
    """The same for other programs, of many things at once: {number of the thing: {plugin: data}}. Each has its
    `collection` already, and may be seen by this person."""
    items = list(items)

    def told(installed) -> dict:
        return {n: _plain(shown.data) for n, shown in _about(request, installed, items)[1].items() if shown.data}

    found = {item.pk: {} for item in items}
    for installed in _that("things"):
        for n, data in running.safely(installed.key, {}, told, installed).items():
            found[n][installed.key] = data
    return found


# ---- the home page


def on_home() -> dict[str, running.Installed]:
    """The plugins with a part there, by the key it has in the order of someone's page."""
    return {f"{MARK}{one.key}": one for one in _that("home")}


def _home(request, installed) -> tuple[Around, Shown | None]:
    around = Around(request, installed)
    shown = installed.feature.on_home(around)
    return around, shown if isinstance(shown, Shown) else None


def of_home(request, installed) -> str:
    """What one shows there, or nothing."""

    def filled() -> str:
        around, shown = _home(request, installed)
        return installed.render(around, shown) if shown else ""

    return running.safely(installed.key, "", filled)


def home_data(request) -> dict[str, dict]:
    """The same for other programs."""

    def told(installed) -> dict | None:
        shown = _home(request, installed)[1]
        return _plain(shown.data) if shown and shown.data else None

    found = {one.key: running.safely(one.key, None, told, one) for one in on_home().values()}
    return {key: data for key, data in found.items() if data}
