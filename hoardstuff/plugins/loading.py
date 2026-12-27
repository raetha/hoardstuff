import importlib
import importlib.util
import logging
import pkgutil
import re
import sys
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from django.conf import settings

from . import included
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


def load(path: Path):
    """A module that isn't part of HoardStuff's own code: a file, or a folder with an __init__.py."""
    name = f"hoardstuff_plugin_{path.stem.replace('-', '_')}"
    start = path / "__init__.py" if path.is_dir() else path
    spec = importlib.util.spec_from_file_location(
        name, start, submodule_search_locations=[str(path)] if path.is_dir() else None
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[name]
        raise
    return module


def _add(found: Found, module) -> None:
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
        found.plugins[cls.key] = cls()


def find(folder: Path) -> Found:
    """Our own plugins, then those in *folder*. One that doesn't work is left out and never stops the rest."""
    found = Found()
    for info in pkgutil.iter_modules(included.__path__):
        _add(found, importlib.import_module(f"{included.__name__}.{info.name}"))
    if not folder.is_dir():
        return found
    for path in sorted(folder.iterdir()):
        if not re.fullmatch(r"[A-Za-z]\w*(\.py)?", path.name) or not (
            path.suffix == ".py" or (path / "__init__.py").is_file()
        ):
            continue
        try:
            _add(found, load(path))
        except Exception as exc:
            log.exception("the plugin %s was left out", path.name)
            found.problems[path.name] = f"{type(exc).__name__}: {exc}"
    return found


@cache
def loaded() -> Found:
    """What this server has. Changes in the folder count from the next start."""
    return find(settings.PLUGINS_DIR)
