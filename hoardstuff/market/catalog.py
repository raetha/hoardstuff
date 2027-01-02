"""Every package there is, on this server or only in the marketplace, as the pages show them."""

from dataclasses import dataclass, field
from functools import cached_property, partial

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff import VERSION, extras, lookup, packages
from hoardstuff.inventory.models import CollectionType
from hoardstuff.inventory.wording import of_package
from hoardstuff.packages import icons, installed
from hoardstuff.plugins import asking, running

from . import listing

SECTIONS = {
    "collections": gettext_lazy("Collections"),
    "features": gettext_lazy("Features"),
    "services": gettext_lazy("Services"),
    "themes": gettext_lazy("Themes"),
}
STATES = {"on": gettext_lazy("In use"), "off": gettext_lazy("Not in use"), "new": gettext_lazy("With an update")}


@dataclass(frozen=True)
class Entry:
    key: str
    section: str
    here: packages.Package | None  # on this server, turned off or not
    listed: listing.Listed | None  # in the marketplace
    on: bool
    held: str = ""  # the version that someone went back to
    within: list = field(default_factory=list, compare=False)  # the subtypes to show under a type: see nested()
    extra: extras.Extra | None = None  # for a feature that is part of HoardStuff itself

    @cached_property
    def spec(self) -> dict:
        return self.here.spec if self.here else self.listed.spec

    def _said(self, word: str) -> str:
        """Something of its description, in the language of whoever is looking."""
        return of_package(self.here or self.listed, word)

    @property
    def name(self) -> str:
        return str(self.extra.name) if self.extra else self._said(self.spec["name"])

    @property
    def about(self) -> str:
        return str(self.extra.about) if self.extra else self._said(self.spec["about"])

    @property
    def icon(self) -> icons.Icon:
        if self.extra:
            return self.extra.icon
        return self.here.icon if self.here else self.listed.icon

    @property
    def colors(self) -> str:
        """Those of a theme, for a style attribute."""
        return packages.colors_in(self.spec)

    @property
    def holds_code(self) -> bool:
        return self.section in installed.HOLDS_CODE and not self.extra

    @property
    def waits_for_yes(self) -> bool:
        return installed.waits_for_yes(self.spec)

    def kept(self, person) -> list[str]:
        """What people have that turning it off hides, or that comes back with it: how many, and no more."""
        return self.extra.kept(person) if self.extra else running.kept(self.key) if self.section == "features" else []

    @property
    def is_type(self) -> bool:
        return self.section == "collections" and "of" not in self.spec

    @property
    def of(self) -> str:
        """The type that a subtype adds to, by its key."""
        return self.spec.get("of", "")

    @property
    def update(self) -> listing.Version | None:
        """A newer version than the one that is here."""
        newest = self.listed.newest if self.here and self.listed else None
        if newest and installed.number(newest.number) > installed.number(self.here.spec["version"]):
            return newest
        return None

    @property
    def asks(self) -> list[str]:
        """What it can do, in words."""
        return asking.in_words(self.spec, self._said) if self.holds_code else []

    @property
    def new_asks(self) -> list[str]:
        """What it could do once updated that it can't do now."""
        if not self.holds_code:
            return []
        there = partial(of_package, self.listed)
        now = asking.in_words(self.spec)
        said = zip(asking.in_words(self.listed.spec), asking.in_words(self.listed.spec, there), strict=True)
        return [translated for one, translated in said if one not in now]

    @property
    def does(self) -> str:
        """What a service does, in words."""
        words = {
            "details": _("Fills in details"), "prices": _("Says what things are worth"),
            "files": _("Reads a file from there"), "account": _("Syncs with your account"),
        }  # fmt: skip
        return " · ".join(words[one] for one in self.spec.get("does", ()) if one in words)

    @cached_property
    def kinds(self) -> list[str]:
        """The types that it is for, or that it belongs to, by name."""
        types = {one.key: one for one in packages.EVERY.values() if one.section == "collections"}
        if of := types.get(self.spec.get("of")):
            return [of_package(of, of.spec["name"])]
        if self.section == "services":
            its = [one for one in types.values() if one.spec.get("lookup") in self.spec["kinds"]]
            return [of_package(one, one.spec["name"]) for one in its]
        if self.section == "features":
            named = {one.spec.get("of", one.key) for one in types.values() if self.key in one.spec.get("plugins", {})}
            return [of_package(types[key], types[key].spec["name"]) for key in sorted(named) if key in types]
        return []

    def matches(self, words: list[str]) -> bool:
        text = packages.plain(" ".join([self.key, self.name, self.about, self.does, *self.kinds]))
        return all(packages.plain(word) in text for word in words)

    def is_now(self, state: str) -> bool:
        return {"on": self.on, "off": not self.on, "new": bool(self.update)}.get(state, True)


def _extra(extra: extras.Extra) -> Entry:
    spec = {"package": extra.key, "name": str(extra.name), "about": str(extra.about), "version": VERSION}
    return Entry(extra.key, "features", packages.Package(spec, section="features"), None, extra.is_on, extra=extra)


def every() -> list[Entry]:
    """In the order of the sections, by name."""
    offered = dict(CollectionType.objects.filter(builtin=True).values_list("slug", "offered"))
    choices, listed = installed.choices(), listing.latest().packages
    found = [_extra(extra) for extra in extras.every().values()]
    for key in (packages.EVERY.keys() | listed.keys()) - extras.APPS.keys():
        here = packages.EVERY.get(key)
        section = here.section if here else listed[key].section
        there = listed.get(key) if not here or here.origin != "own" else None
        on = bool(here) and installed.is_on(here.spec, choices)
        if here and here.is_type:
            on = offered.get(key, on)
        found.append(Entry(key, section, here, there, on, choices["held"].get(key, "")))
    order = list(SECTIONS)
    return sorted(found, key=lambda one: (order.index(one.section), one.name.casefold()))


def entry(key: str) -> Entry | None:
    return next((one for one in every() if one.key == key), None)


def nested(entries: list[Entry]) -> list[Entry]:
    """The same with each subtype under its type, when that is among them too."""
    types, alone = {one.key: one for one in entries if one.is_type}, []
    for one in entries:
        (types[one.of].within if one.of in types else alone).append(one)
    return alone


def needed_by(one: Entry) -> Entry | None:
    """The type that a subtype adds to, when it isn't in use: without that, there is nothing to add to."""
    type_ = entry(one.of) if one.of else None
    return type_ if type_ and not type_.on else None


def is_for_any(one: Entry) -> bool:
    """Whether a service is for no type in particular, such as one that only knows barcodes."""
    return one.section == "services" and not one.spec["kinds"]


def going_along(one: Entry, entries: list[Entry] | None = None) -> list[Entry]:
    """What of goes_with isn't in use yet."""
    return [other for other in goes_with(one, entries) if not other.on]


def goes_with(one: Entry, entries: list[Entry] | None = None) -> list[Entry]:
    """What goes with a type or a subtype: the features it names and the services for it, also those that only know
    barcodes when shops sell such things."""
    if one.section != "collections":
        return []
    entries = entries or every()
    type_ = next((other for other in entries if other.key == one.of), one)
    named = {*one.spec.get("plugins", {}), *type_.spec.get("plugins", {})}
    kind, in_shops = type_.spec.get("lookup"), "sold_as" in type_.spec
    return [
        other
        for other in entries
        if other.key in named
        or other.section == "services"
        and (kind in other.spec["kinds"] or in_shops and is_for_any(other))
    ]


def missing_for(kinds, shop: tuple[str, str] = ("", ""), things=()) -> list[Entry]:
    """The types that people can't start a collection of yet and that a scanned thing would go in: the ones turned off
    here, by how they are looked up, and those in the marketplace, by what a shop says of it or what it looks like."""
    away = [one for one in every() if one.is_type and not one.on]
    signs = {one.key: one.spec["sold_as"] for one in away if "sold_as" in one.spec}
    sold = set(lookup.sold_as(*shop, signs)) if any(shop) else set()
    return [
        one
        for one in away
        if (one.here or one.listed.newest)
        and (one.key in sold or one.spec.get("lookup") in kinds or {*one.spec.get("looks_like", ())} & {*things})
    ]


def named(asked: list[dict]) -> list[dict]:
    """What people asked for, by the key of the type, with what it is called."""
    known = {one.key: one for one in every()} if asked else {}
    return [one | {"entry": known[one["key"]]} for one in asked if one["key"] in known]


def choose(ticked: set[str]) -> None:
    """Saves what a new server starts with, by the ticks of the setup steps. All that isn't ticked is off."""
    entries = [one for one in every() if one.here]
    ticked = ticked | {one.of for one in entries if one.key in ticked and one.of}  # a subtype needs its type
    for one in entries:
        if one.is_type:
            CollectionType.objects.filter(slug=one.key, builtin=True).update(offered=one.key in ticked)
        elif one.extra:
            extras.turn(one.key, one.key in ticked)
    installed.choose(on={one.key: one.key in ticked for one in entries if not one.is_type and not one.extra})


def turn(wanted: set[str], was: set[str]) -> list[Entry]:
    """Turns on what is ticked and wasn't, and off what was ticked and isn't any more. Everything else stays as it
    is, also what someone else changed since the page was opened. Returns what goes with the types that came on and
    is still off, unless it was turned off just now."""
    here = {one.key: one for one in every() if one.here}
    on, off = (wanted - was) & here.keys(), (was - wanted) & here.keys()
    on |= {here[key].of for key in on if here[key].of in here}  # a subtype needs its type
    off -= on
    for now, keys in ((True, on), (False, off)):
        types = [key for key in keys if here[key].is_type]
        CollectionType.objects.filter(slug__in=types, builtin=True).update(offered=now)
    for key in on | off:
        if here[key].extra:
            extras.turn(key, key in on)
    installed.choose(on={key: key in on for key in on | off if not here[key].is_type and not here[key].extra})
    entries = every()
    along = {other.key: other for one in entries if one.key in on for other in going_along(one, entries)}
    return [other for key, other in along.items() if key not in off]


def updates() -> list[Entry]:
    return [one for one in every() if one.update and one.on and not one.held]
