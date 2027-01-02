"""The packages that came later than HoardStuff itself, in the data folder, and which are turned on.

    /data/packages/decks-1.2.0/signed.json, signed.sig, features/decks/…
    /data/packages/choices.json
    /data/unsigned/shelfie-1.0.0/services/shelfie/…

Code in the first folder only runs with the marketplace's signature, which is checked at each start, so a backup or
someone who can write there can't bring any in. Code without one is in a folder of its own, which a backup only fills
after a yes for that alone, and only runs where whoever runs the server allows it in the container's configuration.

What is chosen is a file and not in the database, since the packages are read before there is one. Django isn't needed
here either: `python -m hoardstuff.packages` runs without it."""

import json
import logging
import os
import re
import secrets
import shutil
from pathlib import Path

from hoardstuff import VERSION, env

from . import checking, signing

log = logging.getLogger(__name__)
HOLDS_CODE = ("features", "services")
NAME = re.compile(rf"({checking.PACKAGE.pattern})-({checking.VERSION.pattern})", re.ASCII)
CHOICES, CHANGED = "choices.json", ".changed"
SIGNED_HERE, UNSIGNED = "packages", "unsigned"
KEPT = 3  # versions of a package, so that one can go back


def data() -> Path:
    return Path(env.get("DATA_DIR") or Path(__file__).resolve().parents[2] / "data")


def root() -> Path:
    return data() / SIGNED_HERE


def unsigned() -> Path:
    return data() / UNSIGNED


def allows_unsigned() -> bool:
    """Whether code that nobody checked may be added. Only the container's configuration says so, so that someone who
    gets into an administrator's account can't."""
    return env.flag("UNSIGNED_PLUGINS")


def number(version: str) -> tuple[int, ...]:
    """To compare them with. A test version comes before the version that it is a test of."""
    plain, _dev, test = version.partition("-dev.")
    return (*(int(part) for part in plain.split(".")), int(test) if test else 10**12)


# ---- what someone chose


def choices() -> dict:
    """`on` has the packages that are turned on, and `held` the version of those that someone went back with.

    Until `decided`, which the first start takes care of (market/beginning.py), everything is on that doesn't wait for
    someone's yes, except what is in `off`. That is how it was before servers started with nothing."""
    try:
        said = json.loads((root() / CHOICES).read_text())
        return {
            "decided": "off" not in said,
            "off": [str(key) for key in said.get("off", ())],
            "on": [str(key) for key in (said.get("on", ()) if "off" in said else said["on"])],
            "held": {str(key): str(version) for key, version in said["held"].items()},
        }
    except FileNotFoundError:
        pass
    except (OSError, ValueError, LookupError, AttributeError, TypeError) as exc:
        log.warning("%s can't be read, so every package is on: %s", CHOICES, exc)
    return {"decided": False, "off": [], "on": [], "held": {}}


def waits_for_yes(spec: dict) -> bool:
    """Whether a package asks a website by itself. Only someone who picks that one turns it on, never anything that
    turns on many, so that nothing starts telling others what people have."""
    return bool(spec.get("websites") and spec.get("jobs"))


def is_on(spec: dict, chosen: dict) -> bool:
    key = spec["package"]
    if chosen["decided"]:
        return key in chosen["on"]
    return key not in chosen["off"] and (key in chosen["on"] or not waits_for_yes(spec))


def choose(*, on: dict[str, bool] | None = None, held: dict[str, str | None] | None = None) -> None:
    """Turns packages on or off, and keeps them at a version, or no longer. Counts once HoardStuff has started again."""
    now = choices()
    before = _on_now(now)
    turned = dict.fromkeys(before, True) | (on or {})
    after = [key for key, on_now in turned.items() if on_now]
    kept = {key: version for key, version in (now["held"] | (held or {})).items() if version}
    if {*after} != {*before} or kept != now["held"]:
        _save(after, kept)


def decide(*, keep: bool) -> bool:
    """Writes down what is on, unless that was done before: with *keep* all that is now, or else nothing."""
    now = choices()
    if now["decided"]:
        return False
    _save(_on_now(now) if keep else [], now["held"])
    return True


def _on_now(now: dict) -> list[str]:
    if now["decided"]:
        return now["on"]
    from . import EVERY

    return [key for key, package in EVERY.items() if not package.is_type and is_on(package.spec, now)]


def _save(on: list[str], held: dict[str, str]) -> None:
    write(root() / CHOICES, json.dumps({"on": sorted(on), "held": dict(sorted(held.items()))}, indent=1))
    changed()


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    coming = path.with_name(f".{path.name}-{secrets.token_hex(4)}")
    coming.write_text(text)
    coming.replace(path)


def word() -> str:
    """Another one after each change, so that a process can tell whether it has the packages of now."""
    try:
        return (root() / CHANGED).read_text()
    except OSError:
        return ""


def changed() -> None:
    write(root() / CHANGED, secrets.token_hex(8))


# ---- what is there


def there(where: Path | None = None) -> dict[str, list[tuple[str, str, Path]]]:
    """By package, the section, version and folder of all that are in the data folder, or another like it, the newest
    first. None of them is checked yet."""
    found, where = {}, where or data()
    for folder, sections in ((where / SIGNED_HERE, checking.SECTIONS), (where / UNSIGNED, HOLDS_CODE)):
        for path in folder.iterdir() if folder.is_dir() else ():
            if not (name := NAME.fullmatch(path.name)) or path.is_symlink():
                continue
            key, version = name[1], name[3]
            for section in sections:
                if (path / section / key).is_dir():
                    found.setdefault(key, []).append((section, version, path))
    return {key: sorted(every, key=lambda one: number(one[1]), reverse=True) for key, every in found.items()}


def origin(folder: Path, section: str, key: str, version: str) -> str:
    """Whose word there is for a package: that of the marketplace ("signed") or nobody's ("own"). Raises NotSigned for
    code that may not run."""
    forget_compiled(folder)
    try:
        signing.check_package(folder, section, key, version)
        return "signed"
    except signing.NotSigned:
        if section in HOLDS_CODE and not (folder.parent == unsigned() and allows_unsigned()):
            raise
        return "own"


def forget_compiled(folder: Path) -> None:
    """Takes away what Python compiled of a package. It would run that instead of the code which is checked, and can't
    tell who made it. Raises OSError when it can't be taken away, so that nothing of the package is used."""
    for compiled in list(folder.rglob("__pycache__")):
        try:
            shutil.rmtree(compiled)
        except FileNotFoundError:  # another process does the same
            pass
    if left := next(folder.rglob("__pycache__"), None):
        raise OSError(f"{left} can't be removed")


def look(folder: Path, section: str, key: str, version: str) -> tuple[dict, dict]:
    """What a package in the data folder says, and its translations. Raises Problems when it can't be used here."""
    spec, locale = checking.look(folder / section / key, section)
    if spec["version"] != version:
        raise checking.Problems([f"it says it is version {spec['version']}"])
    if number(needed := spec.get("hoardstuff", "0.0.0")) > number(VERSION):
        raise checking.Problems([f"it needs HoardStuff {needed} or later"])
    return spec, locale


# ---- adding and removing


def add(coming: Path, section: str, key: str, version: str, *, code_alone=False) -> Path:
    """Puts a package that was checked in its place. With *code_alone* it goes where nobody's word is needed."""
    place = (unsigned() if code_alone else root()) / f"{key}-{version}"
    place.parent.mkdir(parents=True, exist_ok=True)
    remove_folder(place)
    os.replace(coming, place)
    changed()
    return place


def remove_folder(path: Path) -> None:
    """Out of the way first, since half a package would be worse than none."""
    if path.exists():
        away = path.with_name(f".away-{secrets.token_hex(4)}")
        path.rename(away)
        shutil.rmtree(away, ignore_errors=True)


def remove(key: str) -> None:
    """Every version that is in the data folder."""
    for _section, _version, folder in there().get(key, ()):
        remove_folder(folder)
    choose(held={key: None})
    changed()


def tidy() -> None:
    """Leaves the newest versions of each package, the one that is held, and nothing that was cut off halfway."""
    held = choices()["held"]
    for key, every in there().items():
        for _section, version, folder in every[KEPT:]:
            if held.get(key) != version:
                remove_folder(folder)
    for folder in (root(), unsigned()):
        for path in folder.glob(".away-*") if folder.is_dir() else ():
            shutil.rmtree(path, ignore_errors=True)
