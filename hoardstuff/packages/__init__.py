"""Types of collections and themes as packages: a folder with a description, and no code.

Ours come from https://github.com/raetha/hoardstuff-marketplace, and `included` holds a copy of them, so that a server
without internet lacks nothing. Never change that copy: change the marketplace and run scripts/get_packages.py.

Nothing here imports from the rest of HoardStuff beside the names of features and what can be read on what, since most
of that needs this."""

from dataclasses import dataclass, field
from functools import cache, cached_property
from pathlib import Path

from . import checking

INCLUDED = Path(__file__).parent / "included"


@dataclass(frozen=True)
class Package:
    spec: dict
    locale: dict[str, dict] = field(default_factory=dict)  # by language

    @property
    def key(self) -> str:
        return self.spec["package"]

    @property
    def lookup(self) -> str:
        return self.spec.get("lookup", "none")

    @cached_property
    def words(self) -> set[str]:
        return checking.words_of(self.spec)

    @cached_property
    def row(self) -> dict:
        """The columns of its CollectionType, in English."""
        spec = self.spec
        return {
            "slug": self.key, "name": spec["name"], "noun": spec["noun"], "maker_label": spec.get("maker", ""),
            "shape": spec["shape"], "view": spec.get("view", ""), "sections": spec.get("sections", ""),
            "additions": spec.get("additions", ""), "lookup": self.lookup, "signable": spec.get("signable", False),
            "fields": [{name: value for name, value in one.items() if name != "called"} for one in spec["fields"]],
        }  # fmt: skip


def found(folder: Path, section: str) -> list[Package]:
    """The packages of a section, by name. One that is wrong stops everything: ours are checked before they get here."""
    return [Package(*checking.look(path, section)) for path in sorted((folder / section).iterdir()) if path.is_dir()]


COLLECTIONS = found(INCLUDED, "collections")
THEMES = {package.key: package for package in found(INCLUDED, "themes")}


@cache
def colors(theme: str) -> str:
    """The colours of a theme for a style attribute, or nothing for one that is in app.css."""
    if theme not in THEMES:
        return ""
    light, dark = (THEMES[theme].spec[mode] for mode in ("light", "dark"))
    return ";".join(f"--{name}:light-dark({light[name]},{dark[name]})" for name in checking.COLORS)


_BY_LOOKUP = {package.lookup: package.spec for package in COLLECTIONS}


def about(lookup: str) -> dict:
    """What the package says about things that are looked up like this. Nothing for what no package is about."""
    return _BY_LOOKUP.get(lookup, {})


@cache
def statistics(lookup: str) -> dict:
    """What the statistics of a type show, by what its things are looked up as. A type that someone made with a detail
    called as in a package, such as its pages, gets the sums of that one."""
    if spec := about(lookup):
        return spec.get("statistics", {})
    facts = {}
    for package in COLLECTIONS:
        for fact in package.spec.get("statistics", {}).get("facts", ()):
            facts.setdefault(fact["sum"], fact)
    return {"facts": list(facts.values())}
