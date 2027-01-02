"""The plugins with features that this server has, and calling them.

HoardStuff's own pages ask here. What a plugin says there is left out when it fails, so that a plugin can break its own
pages but never those of a collection or a thing."""

import hashlib
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache, cached_property, partial
from pathlib import Path

from django.db.models import Count
from django.middleware.csrf import get_token
from django.template import Context, Engine
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from hoardstuff import packages
from hoardstuff.bundles.kinds import Kind, Words
from hoardstuff.lookup import limits
from hoardstuff.packages import code, texts

from . import speaking
from .loading import load

log = logging.getLogger(__name__)
# What every template of a plugin can use.
TAGS = ["django.templatetags.i18n", "hoardstuff.inventory.wording", "hoardstuff.plugins.tags"]


@dataclass
class Page:
    address: re.Pattern
    method: Callable
    post: bool


@dataclass
class Installed:
    spec: dict  # what its plugin.json says
    folder: Path
    feature: object
    words: speaking.Words
    kinds: dict[str, Kind] = field(default_factory=dict)
    pages: list[Page] = field(default_factory=list)
    learns: dict[str, Kind] = field(default_factory=dict)  # what its jobs find out: bundles/learning.py

    @property
    def key(self) -> str:
        return self.spec["package"]

    @property
    def asks(self) -> dict:
        return self.spec.get("permissions", {})

    @property
    def name(self) -> str:
        return self.words.gettext(self.spec["name"])

    def __hash__(self):
        return hash(self.key)

    @cached_property
    def engine(self) -> Engine:
        """Its templates get a place of their own: they find none of HoardStuff's, nor what those are given."""
        return Engine(dirs=[self.folder / "templates"], builtins=TAGS)

    def page(self, rest: str) -> tuple[Page, list[int]] | None:
        """The page at this address, and the numbers in it."""
        for page in self.pages:
            if found := page.address.fullmatch(rest):
                return page, [int(number) for number in found.groups()]
        return None

    def address(self, shelf: int, rest: str) -> str:
        return reverse("plugin_page", args=[shelf, self.key, rest])

    @cache  # noqa: B019  there is one of these for each plugin, for as long as the server runs
    def file(self, name: str) -> str:
        """Where a browser gets a file of the plugin. Another file is at another address, so it can be kept for good."""
        mark = hashlib.sha256((self.folder / "files" / name).read_bytes()).hexdigest()[:12]
        return reverse("plugin_file", args=[self.key, mark, name])

    def scripts(self, page: str) -> list[str]:
        """The addresses of its scripts for this kind of page, in the order they go."""
        return [self.file(name) for name in self.spec.get("scripts", {}).get(page, ())]

    @property
    def camera_scripts(self) -> list[str]:
        return self.scripts("camera")

    @property
    def photo_scripts(self) -> list[str]:
        return self.scripts("photo")

    def render(self, here, shown) -> str:
        """A template of the plugin, filled in."""
        given = shown.context | {"here": here, "csrf_token": get_token(here._request)}
        with self.words.first():
            html = self.engine.get_template(shown.template).render(Context(given))
        if wrong := code.in_shown(html):
            raise ValueError(f"{shown.template} of {self.key} shows {wrong[0]}")
        return html


def _kind(installed: Installed, name: str, says: dict) -> Kind:
    feature, key = installed.feature, installed.key

    def check(data: dict) -> dict | None:
        found = safely(key, None, feature.takes, name, data, partial(packages.told, key))
        return found if isinstance(found, dict) else None

    def called(bundle) -> str:
        return str(safely(key, bundle.name, feature.called, name, bundle.name, dict(bundle.data)))

    holds = says.get("holds", False)
    return Kind(
        key, name, says.get("says", {}), parts=tuple(says.get("parts", ("",))), owned=says.get("owned", False),
        holds=holds, open=tuple(says.get("open", ())), most=says.get("most", 200), check=check, called=called,
        words=Words(**feature.words[name]) if holds else None,
    )  # fmt: skip


def start(package: packages.Package) -> Installed:
    """Runs the code of a plugin for the first time."""
    from . import features  # it needs the tables to be there

    module = load(package)
    classes = [
        thing
        for thing in vars(module).values()
        if isinstance(thing, type) and issubclass(thing, features.Feature) and thing.__module__ == module.__name__
    ]
    if len(classes) != 1:
        raise ValueError("its __init__.py has to have one class that is a Feature")
    if classes[0].api != features.API:
        raise ValueError(f"it is written for version {classes[0].api} of plugins, and this server has {features.API}")
    installed = Installed(package.spec, package.folder, feature := classes[0](), speaking.Words(package))
    feature._folder = package.folder
    if ("pictures" in installed.asks) != isinstance(feature, features.Sight):
        raise ValueError("it has to ask for “pictures” to be a Sight, and the other way round")
    installed.kinds = {name: _kind(installed, name, says) for name, says in package.spec.get("keeps", {}).items()}
    installed.learns = {
        name: Kind(package.key, name, says["says"]) for name, says in package.spec.get("learns", {}).items()
    }
    limits.keep(module.__name__, package.spec.get("websites", ()))
    for name in package.spec.get("jobs", {}):
        if name not in vars(classes[0]):
            raise ValueError(f"its plugin.json has the job “{name}”, which its class doesn't")
    ways = {"things": "on_things", "home": "on_home"}
    if {where for where, way in ways.items() if way in vars(classes[0])} != {*package.spec.get("shows", ())}:
        raise ValueError("what it “shows” in its plugin.json has to be what its class has: on_things and on_home")
    if "home" in package.spec.get("shows", ()) and not (isinstance(feature.home, tuple) and len(feature.home) == 2):
        raise ValueError("its part of the home page needs “home”, with its name and what is in it")
    for name in vars(classes[0]):
        method = getattr(feature, name)
        if callable(method) and (page := getattr(method, "page", None)):
            address, post = page
            pattern = re.compile(re.escape(address).replace("<n>", r"(\d{1,18})"), re.ASCII)
            installed.pages.append(Page(pattern, method, post))
    return installed


@cache
def loaded() -> dict[str, Installed]:
    """By name. One that doesn't work is left out and never stops the rest."""
    found = {}
    for package in packages.PLUGINS.values():
        try:
            found[package.key] = start(package)
        except Exception:
            log.exception("the plugin %s was left out", package.key)
    return found


def kinds() -> list[Kind]:
    return [kind for installed in loaded().values() for kind in installed.kinds.values()]


def safely(key: str, otherwise, ask: Callable, *given):
    """What a plugin says, or *otherwise* when that fails."""
    try:
        return ask(*given)
    except Exception:
        log.exception("the plugin %s failed", key)
        return otherwise


@cache
def _script_texts() -> list[tuple[Installed, texts.Text]]:
    return [
        (installed, text)
        for installed in loaded().values()
        for path in sorted((installed.folder / "files").glob("*.js"))
        for _where, text in texts.in_script(path.read_text(encoding="utf-8"), path.name)
    ]


def in_scripts(language: str, numbers: list[int]) -> dict[str, str | list[str]]:
    """What the scripts of plugins say in a language, as Django gives it to scripts. What depends on a number comes
    once for each of *numbers*, since a plugin may tell apart more or fewer than HoardStuff's translation does."""
    found = {}
    for installed, text in _script_texts():
        key = f"{text.context}{speaking.BETWEEN}{text.one}" if text.context else text.one
        if text.many:
            said = [installed.words.find_count(text.one, number, text.context, language) for number in numbers]
        else:
            said = installed.words.find(text.one, text.context, language)
        if said and all(said):
            found.setdefault(key, said)
    return found


# ---- for the pages of HoardStuff


def kept(key: str) -> list[str]:
    """How many bundles people have of a plugin, by kind, also while it is off, and those of collections in the bin."""
    from hoardstuff.bundles.models import Bundle

    found, names = [], {kind.key: kind.words.many for kind in kinds() if kind.plugin == key and kind.words}
    rows = Bundle.objects.filter(plugin=key).order_by("kind").values_list("kind")
    for name, total in rows.annotate(total=Count("pk")):
        if many := names.get(name):
            found.append(_("%(many)s: %(total)s") % {"many": many, "total": total})
        else:
            found.append(
                ngettext("%(total)s thing that people made with it", "%(total)s things that people made with it", total)
                % {"total": total}
            )
    return found


def sight() -> Installed | None:
    """The plugin that recognizes what is in pictures."""
    return next((one for one in loaded().values() if "pictures" in one.asks), None)


def camera_of(plugins: dict) -> Installed | None:
    """The plugin that knows things of a type by their picture. *plugins* are those that the type names."""
    return next((one for name, one in loaded().items() if name in plugins and "camera" in one.asks), None)


def views_of(kind) -> dict[str, str]:
    """The views that plugins add to collections of this type."""
    return {
        key: label
        for name, installed in loaded().items()
        if name in kind.plugins
        for key, label in installed.feature.views.items()
    }


def view(request, shelf, key: str) -> str | None:
    """One of those, filled in. None when it isn't of a plugin."""
    from .here import Here

    for name, installed in loaded().items():
        if name in shelf.type.plugins and key in installed.feature.views:
            here = Here(request, shelf, installed)
            return safely(name, "", lambda: installed.render(here, installed.feature.view(here, key)))  # noqa: B023
    return None


def begin(request, shelf) -> dict[str, str]:
    """What plugins offer to begin with in an empty collection, by address."""
    from .here import Here

    found = {}
    for name, installed in loaded().items():
        if name in shelf.type.plugins:
            offered = safely(name, {}, installed.feature.begin, Here(request, shelf, installed))
            found |= {address: label for address, label in offered.items() if is_ours(address)}
    return found


def is_ours(address: str) -> bool:
    """Whether it leads to a page of this site. A plugin leads nowhere else."""
    return address.startswith("/") and not address.startswith(("//", "/\\"))


def size_of(request, bundle, rows) -> str:
    """How much is in a bundle, as its plugin says it. *rows* are what bundles.inside_of() gives."""
    from .here import Bundle, Here, Row

    installed = loaded()[bundle.plugin]
    here = Here(request, bundle.collection, installed)
    rows = [Row(row, here) for row in rows]
    return str(safely(bundle.plugin, "", installed.feature.size, here, Bundle(bundle, here), rows))


def part_for(request, bundle, item) -> str:
    """The part of a bundle that a thing belongs in. Nothing for the first."""
    from .here import Bundle, Here, Thing

    installed = loaded()[bundle.plugin]
    here = Here(request, bundle.collection, installed)
    part = safely(bundle.plugin, "", installed.feature.part_for, here, Bundle(bundle, here), Thing(item, here))
    return part if part in installed.kinds[bundle.kind].parts else ""


def start_address(kind: Kind, shelf) -> str:
    """The page where someone starts such a bundle, or nothing."""
    installed = loaded()[kind.plugin]
    return installed.address(shelf.pk, "new/") if installed.page("new/") else ""
