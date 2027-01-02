"""Types of collections, themes and plugins as packages: a folder with a description. Only plugins hold code.

Ours come from https://github.com/raetha/hoardstuff-marketplace, and `included` holds a copy of them, so that a server
without internet lacks nothing. Never change that copy: change the marketplace and run scripts/get_packages.py. Newer
ones and others are in the data folder (installed.py). All are read once, when HoardStuff starts.

Nothing here imports from the rest of HoardStuff beside the names of features and what can be read on what, since most
of that needs this."""

import json
import logging
import unicodedata
from dataclasses import dataclass, field, replace
from functools import cache, cached_property
from pathlib import Path

from hoardstuff import TESTS

from . import checking, icons, installed, po, signing, texts

log = logging.getLogger(__name__)
INCLUDED = Path(__file__).parent / "included"


@dataclass(frozen=True)
class Package:
    spec: dict
    locale: dict[str, po.Catalog] = field(default_factory=dict)  # by language
    folder: Path | None = None
    section: str = "collections"
    origin: str = "included"  # or "signed", from the marketplace, or "own", which nobody checked

    def __hash__(self):
        return hash(self.key)

    @property
    def key(self) -> str:
        return self.spec["package"]

    @property
    def is_type(self) -> bool:
        return self.section == "collections" and "of" not in self.spec

    @property
    def lookup(self) -> str:
        return self.spec.get("lookup", "none")

    @cached_property
    def icon(self) -> icons.Icon:
        return icons.read(self.folder) if self.folder else ()

    @cached_property
    def words(self) -> set[str]:
        return texts.words_of(self.spec)

    def catalogs(self, language: str) -> tuple[po.Catalog, ...]:
        """Its translations for someone who reads this language, the best first: one for Portuguese will do in Brazil
        for what has none of its own."""
        return catalogs_in(self.locale, language)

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


def catalogs_in(locale: dict[str, po.Catalog], language: str) -> tuple[po.Catalog, ...]:
    return tuple(locale[code] for code in dict.fromkeys((language, language.partition("-")[0])) if code in locale)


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
        Package(*checking.look(path, section), path, section)
        for path in sorted((folder / section).iterdir())
        if path.is_dir()
    ]


def _as_a_test(package: Package) -> Package:
    """Ours as a test build has it. Its version may not be released yet, and change until it is, so it says from when
    the copy is, as test versions of the marketplace do."""
    return replace(package, spec=package.spec | {"version": f"{package.spec['version']}-dev.{_copied_at()}"})


@cache
def _copied_at() -> str:
    return json.loads((INCLUDED / "from.json").read_text())["at"]


def _from_data_folder(section: str, version: str, place: Path, key: str) -> Package | None:
    """One that was installed, or None when it can't be used."""
    folder = place / section / key
    try:
        origin = installed.origin(place, section, key, version)
        spec, locale = checking.look(folder, section)
        if spec["version"] != version:
            raise checking.Problems([f"it says it is version {spec['version']}"])
        return Package(spec, locale, folder, section, origin)
    except (signing.NotSigned, checking.Problems, OSError, ValueError, LookupError, TypeError) as exc:
        log.error("version %s of the package %s was left out: %s", version, key, exc)
        return None


def _every() -> dict[str, Package]:
    """Each package that is here, turned off or not: the version that someone chose, or else the newest that works."""
    every = {package.key: package for section in checking.SECTIONS for package in found(INCLUDED, section)}
    if TESTS:
        every = {key: _as_a_test(package) for key, package in every.items()}
    INCLUDED_VERSIONS.update({key: package.spec["version"] for key, package in every.items()})
    held = installed.choices()["held"]
    for key, versions in installed.there().items():
        ours = every.get(key)
        for section, version, place in sorted(versions, key=lambda one: one[1] != held.get(key)):
            if ours and held.get(key) == ours.spec["version"]:
                break
            if ours and section != ours.section:
                continue
            newer = not ours or installed.number(version) > installed.number(ours.spec["version"])
            if not newer and held.get(key) != version:
                continue
            package = _from_data_folder(section, version, place, key)
            if package and not (ours and package.origin == "own"):  # nobody takes the place of one of ours
                every[key] = package
                break
    return every


def _with_types(every: list[Package]) -> tuple[list[Package], list[Package]]:
    """The types, and what adds to one of them."""
    types = {package.key: package for package in every if "of" not in package.spec}
    subtypes = []
    for package in (one for one in every if "of" in one.spec):
        type_ = types.get(package.spec["of"])
        if wrong := checking.beside_its_type(package.spec, type_ and type_.spec):
            if package.origin == "included" and (not type_ or type_.origin == "included"):
                raise checking.Problems(wrong)
            log.error("the package %s was left out: %s", package.key, " ".join(wrong))
        else:
            subtypes.append(package)
    return list(types.values()), subtypes


INCLUDED_VERSIONS: dict[str, str] = {}  # of those that come with HoardStuff
USED = installed.word()  # what was chosen when this process started
EVERY = dict(sorted(_every().items()))
_CHOSEN = installed.choices()


def _on(section: str) -> list[Package]:
    """Those of a section, by name. A type is never off here: the database says which are offered."""
    return [
        package
        for package in EVERY.values()
        if package.section == section and (package.is_type or installed.is_on(package.spec, _CHOSEN))
    ]


COLLECTIONS, SUBTYPES = _with_types(_on("collections"))
THEMES = {package.key: package for package in _on("themes")}
PLUGINS = {package.key: package for package in _on("features")}  # plugins/running.py runs them
EVERYWHERE = {key for key, package in PLUGINS.items() if "everywhere" in package.spec.get("permissions", {})}
SERVICES = {package.key: package for package in _on("services")}  # and plugins/loading.py these


def usual() -> dict[str, bool]:
    """All that can be turned on without asking, for installed.choose. Types are in the database."""
    return {
        key: True for key, package in EVERY.items() if not package.is_type and not installed.waits_for_yes(package.spec)
    }


def lacks(keys) -> bool:
    """Whether this process started without some of these."""
    return any(not installed.is_on(EVERY[key].spec, _CHOSEN) for key in keys)


def changing() -> bool:
    """Whether something was installed or turned off that this process doesn't know yet."""
    return installed.word() != USED


@cache
def colors(theme: str) -> str:
    """The colours of a theme for a style attribute, or nothing for one that is in app.css."""
    return colors_in(THEMES[theme].spec) if theme in THEMES else ""


def colors_in(spec: dict) -> str:
    """The same for what a theme says, whether it is on this server or not."""
    light, dark = (spec[mode] for mode in ("light", "dark"))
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


def _by_lookup(types: list[Package]) -> dict[str, dict]:
    """What is said about things that are looked up alike. Several types can be, such as manga and comics: then ours
    says it, also after an update from the marketplace."""
    ours_last = sorted(types, key=lambda one: one.key in INCLUDED_VERSIONS)
    return {package.lookup: package.spec for package in ours_last if package.lookup not in checking.GENERAL}


_BY_LOOKUP = _by_lookup(COLLECTIONS)
_BY_SLUG = {package.key: package.spec for package in COLLECTIONS}


def of_each(part: str) -> dict[str, dict]:
    """One part of what the packages say, such as their features, by what things are looked up as."""
    return {lookup: spec[part] for lookup, spec in _BY_LOOKUP.items() if part in spec}


def about(lookup: str) -> dict:
    """What the package says about things that are looked up like this. Nothing for what no package is about."""
    return _BY_LOOKUP.get(lookup, {})


def about_type(kind) -> dict:
    """What its package says about a CollectionType. For one that someone made, or whose package is gone, that is what
    is said about things that are looked up alike."""
    return kind.builtin and _BY_SLUG.get(kind.slug) or about(kind.lookup)


def plugins_of_type(kind) -> dict[str, dict]:
    """The plugins for a CollectionType: those that its package names, each with what it tells the plugin, and those
    for every type."""
    return dict.fromkeys(EVERYWHERE, {}) | about_type(kind).get("plugins", {})


def plugins_of(lookup: str) -> dict[str, dict]:
    """The plugins that the package of a type names, each with what it tells the plugin about the type as a whole."""
    return about(lookup).get("plugins", {})


def with_plugin(plugin: str) -> set[str]:
    """How the types that a plugin is for are looked up, among those that come as a package."""
    return {
        package.lookup for package in COLLECTIONS if plugin in EVERYWHERE or plugin in package.spec.get("plugins", {})
    }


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
