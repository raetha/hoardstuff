"""The places that details and market prices come from, in the order the pages about them show."""

from dataclasses import dataclass

from django.utils.translation import gettext as _

from hoardstuff.inventory.builtin_types import BUILTIN_TYPES
from hoardstuff.inventory.wording import said
from hoardstuff.lookup import ASKS
from hoardstuff.plugins import Plugin, loading

NAMES = {kind["lookup"]: kind["name"] for kind in BUILTIN_TYPES}


@dataclass(frozen=True)
class Source:
    plugin: Plugin
    kinds: tuple[str, ...]  # the kinds of collection it is for, in the order of the built-in types

    @property
    def gives(self) -> str:
        prices, details = self.plugin.can("worth"), _details(self.plugin)
        if prices and details:
            return _("Details and market prices")
        return _("Market prices") if prices else _("Details")

    @property
    def covers(self) -> str:
        """The types it is for, when there are several."""
        return "" if len(self.kinds) == 1 else ", ".join(said(NAMES[kind]) for kind in self.kinds)


def _details(plugin: Plugin) -> bool:
    return any(plugin.can(how) for how in ("search", "by_identifier", "in_shops"))


def _kinds(plugin: Plugin) -> tuple[str, ...]:
    named = {*plugin.kinds, *plugin.series_kinds}
    if plugin.can("in_shops"):  # it is asked whenever the others don't know a barcode
        named |= set(ASKS)
    return tuple(kind for kind in NAMES if kind in named)


def every() -> list[Source]:
    plugins = loading.loaded().plugins.values()
    found = [Source(p, _kinds(p)) for p in plugins if _details(p) or p.can("worth") or p.lookup_key]
    return sorted(found, key=lambda source: (source.plugin.rank, str(source.plugin.name).lower()))


def choices(chosen: str) -> tuple[str, list[tuple[str, str]]]:
    """The kind to show, or nothing for all of them, and those to choose from with their names."""
    some = {kind for source in every() for kind in source.kinds}
    kinds = [(kind, said(name)) for kind, name in NAMES.items() if kind in some]
    return chosen if chosen in some else "", kinds


def sections(kind: str = "") -> list[tuple[str, list[Source]]]:
    """Every source, or those for one kind, under the type it is for. Those for several come last."""
    found = [source for source in every() if not kind or kind in source.kinds]
    parts = [(said(name), [s for s in found if s.kinds == (one,)]) for one, name in NAMES.items()]
    parts.append((_("Several types"), [s for s in found if len(s.kinds) != 1]))
    return [(name, sources) for name, sources in parts if sources]
