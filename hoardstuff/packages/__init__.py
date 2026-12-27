"""Types of collections, themes and plugins as packages: a folder with a description. Only plugins hold code.

Ours come from https://github.com/raetha/hoardstuff-marketplace, and `included` holds a copy of them, so that a server
without internet lacks nothing. Never change that copy: change the marketplace and run scripts/get_packages.py.

Nothing here imports from the rest of HoardStuff beside the names of features and what can be read on what, since most
of that needs this."""

import unicodedata
from dataclasses import dataclass, field
from functools import cache, cached_property
from pathlib import Path

from . import checking

INCLUDED = Path(__file__).parent / "included"


@dataclass(frozen=True)
class Package:
    spec: dict
    locale: dict[str, dict] = field(default_factory=dict)  # by language
    folder: Path | None = None

    def __hash__(self):
        return hash(self.key)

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
            "fields": _fields(spec),
        }  # fmt: skip


def _fields(spec: dict) -> list[dict]:
    """The details of a type, with what its subtypes add. Such a detail says in `of` which things have it."""
    fields = [{name: value for name, value in one.items() if name != "called"} for one in spec["fields"]]
    by_key = {field["key"]: field for field in fields}
    for subtype in (package.spec for package in SUBTYPES if package.spec["of"] == spec["package"]):
        for key, choice in subtype.get("choices", {}).items():
            by_key[key]["options"] = list(dict.fromkeys([*by_key[key]["options"], *choice["options"]]))
        way, names = next(iter(subtype["is"].items()))
        for one in subtype.get("fields", ()):
            if one["key"] in by_key:
                by_key[one["key"]]["of"][way] += names
                continue
            by_key[one["key"]] = {name: value for name, value in one.items() if name != "called"}
            by_key[one["key"]]["of"] = {way: [*names]}
            fields.append(by_key[one["key"]])
    return fields


def found(folder: Path, section: str) -> list[Package]:
    """The packages of a section, by name. One that is wrong stops everything: ours are checked before they get here."""
    return [
        Package(*checking.look(path, section), path) for path in sorted((folder / section).iterdir()) if path.is_dir()
    ]


def _with_types(every: list[Package]) -> tuple[list[Package], list[Package]]:
    """The types, and what adds to one of them."""
    types = {package.key: package.spec for package in every if "of" not in package.spec}
    subtypes = [package for package in every if "of" in package.spec]
    for package in subtypes:
        if wrong := checking.beside_its_type(package.spec, types.get(package.spec["of"])):
            raise checking.Problems(wrong)
    return [package for package in every if package.key in types], subtypes


COLLECTIONS, SUBTYPES = _with_types(found(INCLUDED, "collections"))
THEMES = {package.key: package for package in found(INCLUDED, "themes")}
PLUGINS = {package.key: package for package in found(INCLUDED, "features")}  # plugins/running.py runs them
SERVICES = {package.key: package for package in found(INCLUDED, "services")}  # and plugins/loading.py these


@cache
def colors(theme: str) -> str:
    """The colours of a theme for a style attribute, or nothing for one that is in app.css."""
    if theme not in THEMES:
        return ""
    light, dark = (THEMES[theme].spec[mode] for mode in ("light", "dark"))
    return ";".join(f"--{name}:light-dark({light[name]},{dark[name]})" for name in checking.COLORS)


def plain(name: str) -> str:
    """Only the letters and digits, since capitals, accents and spaces never matter in what people type."""
    return "".join(letter for letter in unicodedata.normalize("NFKD", name.casefold()) if letter.isalnum())


_CALLED = {
    (package.spec["of"], way, plain(name)): package
    for package in SUBTYPES
    for way, names in package.spec["is"].items()
    for name in names
}


def subtype(of: str, says) -> Package | None:
    """Which subtype of a type a thing is. *says* gives what the thing has for "maker" or "data.format"."""
    for way in {way for type_, way, _name in _CALLED if type_ == of}:
        if found := _CALLED.get((of, way, plain(str(says(way) or "")))):
            return found
    return None


_BY_LOOKUP = {package.lookup: package.spec for package in COLLECTIONS}


def about(lookup: str) -> dict:
    """What the package says about things that are looked up like this. Nothing for what no package is about."""
    return _BY_LOOKUP.get(lookup, {})


def plugins_of(lookup: str) -> dict[str, dict]:
    """The plugins that the package of a type names, each with what it tells the plugin about the type as a whole."""
    return about(lookup).get("plugins", {})


def with_plugin(plugin: str) -> set[str]:
    """How the types that name a plugin are looked up."""
    return {lookup for lookup, spec in _BY_LOOKUP.items() if plugin in spec.get("plugins", {})}


def told(plugin: str, maker: str) -> dict:
    """What a package tells a plugin about the things of one maker, such as a card game. Its own part of the package,
    and the name the maker goes by. Nothing for a maker that no package is about."""
    for (_type, way, name), package in _CALLED.items():
        if way == "maker" and name == plain(maker) and plugin in package.spec.get("plugins", {}):
            return package.spec["plugins"][plugin] | {"name": package.spec["is"]["maker"][0]}
    return {}


def told_of(plugin: str) -> list[str]:
    """The makers that a package tells a plugin something about."""
    return [
        package.spec["is"]["maker"][0]
        for package in SUBTYPES
        if "maker" in package.spec["is"] and plugin in package.spec.get("plugins", {})
    ]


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
