import importlib.util
import logging
import re
import sys
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from django.conf import settings

from hoardstuff import packages
from hoardstuff.lookup import limits
from hoardstuff.packages import icons

from . import our_export, speaking
from .base import API, Plugin

log = logging.getLogger(__name__)


@dataclass
class Found:
    plugins: dict[str, Plugin] = field(default_factory=dict)
    problems: dict[str, str] = field(default_factory=dict)  # by file name, for whoever runs the server


def in_module(module) -> list[type[Plugin]]:
    """The plugins a module defines, not the ones it imports."""
    return [
        thing
        for thing in vars(module).values()
        if isinstance(thing, type) and issubclass(thing, Plugin) and thing.__module__ == module.__name__ and thing.key
    ]


def module_name(path: Path, what: str) -> str:
    return f"hoardstuff_{what}_{path.stem.replace('-', '_')}"


def load(path: Path, what: str = "plugin", package: packages.Package | None = None):
    """A module that isn't part of HoardStuff's own code: a file, or a folder with an __init__.py. What it marks for
    translation is looked up in its *package* first."""
    name = module_name(path, what)
    start = path / "__init__.py" if path.is_dir() else path
    spec = importlib.util.spec_from_file_location(
        name, start, submodule_search_locations=[str(path)] if path.is_dir() else None
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        with speaking.loading(package):
            spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[name]
        raise
    return module


def _does(plugins: list[Plugin]) -> set[str]:
    """What the plugins of a package do, as its service.json has to say it."""
    details = ("by_identifier", "in_shops", "search", "by_id", "whole_series", "everything_of", "additions")
    does = {
        "details": any(one.can(way) for one in plugins for way in details),
        "prices": any(one.can("worth") for one in plugins),
        "files": any(one.reads_files for one in plugins),
        "account": any(one.pulls for one in plugins),
    }
    return {name for name, yes in does.items() if yes}


@cache
def _service(package: packages.Package):
    """The module of a service, which is kept to what its package says."""
    spec = package.spec
    limits.keep(module_name(package.folder, "service"), spec["websites"])
    module = load(package.folder, "service", package)
    classes = in_module(module)
    for cls in classes:
        cls.family = frozenset(one.key for one in classes)
    made = [cls() for cls in classes]
    if (does := _does(made)) != {*spec["does"]}:
        raise ValueError(f"its service.json says it does {', '.join(spec['does'])}, but it does {', '.join(does)}")
    if (kinds := {kind for one in made for kind in (*one.kinds, *one.series_kinds)}) != {*spec["kinds"]}:
        raise ValueError(f"its service.json has other “kinds” than its code, which has {', '.join(sorted(kinds))}")
    return module


def _add(found: Found, module, icon: icons.Icon = ()) -> None:
    classes = in_module(module)
    if not classes:
        raise ValueError("there is no plugin with a key in it")
    for cls in classes:
        if cls.api != API:
            raise ValueError(f"it is written for version {cls.api} of plugins, and this server has version {API}")
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,29}", cls.key) or not cls.name:
            raise ValueError("it needs a name, and a key of 2 to 30 small letters, digits and dashes")
        if cls.lookup_key and cls().pulls:
            raise ValueError("someone's account and a key for looking things up need a plugin each")
        if cls.key in found.plugins:
            raise ValueError(f"there already is a plugin with the key {cls.key}")
    for cls in classes:
        found.plugins[cls.key] = made = cls()
        made.icon = icon


def find(folder: Path) -> Found:
    """The services, then what is in *folder*. One that doesn't work is left out and never stops the rest."""
    found = Found()
    _add(found, our_export)
    for package in packages.SERVICES.values():
        try:
            _add(found, _service(package), package.icon)
        except Exception as exc:
            log.exception("the service %s was left out", package.key)
            found.problems[package.key] = f"{type(exc).__name__}: {exc}"
    if not folder.is_dir():
        return found
    for path in sorted(folder.iterdir()):
        if not re.fullmatch(r"[A-Za-z]\w*(\.py)?", path.name) or not (
            path.suffix == ".py" or (path / "__init__.py").is_file()
        ):
            continue
        try:
            _add(found, load(path), icons.read(path) if path.is_dir() else ())
        except Exception as exc:
            log.exception("the plugin %s was left out", path.name)
            found.problems[path.name] = f"{type(exc).__name__}: {exc}"
    return found


@cache
def loaded() -> Found:
    """What this server has. Changes in the folder count from the next start."""
    return find(settings.PLUGINS_DIR)
