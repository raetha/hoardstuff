"""Putting a package on this server: one from the marketplace, or a file that an administrator adds."""

import io
import json
import logging
import re
import shutil
import tempfile
import zlib
from pathlib import Path, PurePosixPath

from django.utils.translation import gettext as _

from hoardstuff import VERSION, needs, packages
from hoardstuff.packages import checking, installed, signing
from hoardstuff.plugins.files import BadFile, open_zip

from . import listing

log = logging.getLogger(__name__)
MOST = 40 * 1024 * 1024  # of the file, and of everything in it
FILES = 300
PLAIN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")
MAIN = {file: section for section, file in checking.SECTIONS.items()}


class Refused(Exception):
    """Why a package can't be added, for whoever tried. *problems* are those that its maker has to put right."""

    def __init__(self, text: str, problems: list[str] = ()):
        super().__init__(text)
        self.problems = list(problems)


def _unpack(content: bytes, to: Path) -> tuple[str, dict]:
    """Its files, in the folders that installed.py says, with the section and what the package says. The zip file may
    also be of only the package's folder, as someone makes one by hand."""
    with open_zip(io.BytesIO(content)) as file:
        members = [one for one in file.infolist() if not one.is_dir()]
        if len(members) > FILES or sum(one.file_size for one in members) > MOST:
            raise Refused(_("There is far more in this file than a package has."))
        paths = [PurePosixPath(one.filename) for one in members]
        if any(
            path.is_absolute() or not all(PLAIN.fullmatch(part) and part != "__pycache__" for part in path.parts)
            for path in paths
        ):
            raise Refused(_("There are files with odd names in this one."))
        mains = [path for path in paths if path.name in MAIN]
        if len(mains) != 1:
            raise Refused(_("This isn't a package: one has a single file such as plugin.json or theme.json."))
        section, base = MAIN[mains[0].name], mains[0].parent
        said = _member(file, str(mains[0]))
        try:
            spec = json.loads(said)
            key = spec["package"]
        except (ValueError, LookupError, TypeError, RecursionError) as exc:
            raise Refused(_("Its %s can't be read.") % mains[0].name) from exc
        if not isinstance(key, str) or not checking.PACKAGE.fullmatch(key) or len(key) > 60:
            raise Refused(_("Its %s can't be read.") % mains[0].name)
        left = MOST
        for path in paths:
            if path.is_relative_to(base):
                place = to / section / key / path.relative_to(base)
            elif str(path) in (signing.SIGNED, signing.SIGNATURE):
                place = to / path
            else:
                raise Refused(_("There is more than one package in this file, or something beside it."))
            found = _member(file, str(path), left)
            left -= len(found)
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_bytes(found)
    return section, spec


def _member(file, name: str, most: int = 1024 * 1024) -> bytes:
    try:
        with file.open(name) as member:
            found = member.read(most + 1)
    except (KeyError, zlib.error, EOFError, RuntimeError, NotImplementedError, OSError, ValueError) as exc:
        raise Refused(_("This file is damaged.")) from exc
    if len(found) > most:
        raise Refused(_("There is far more in this file than a package has."))
    return found


def take(content: bytes, *, expected: tuple[str, str] | None = None, trusted=False) -> packages.Package:
    """Checks the package in a zip file, and puts it in its place. Counts once HoardStuff has started again.

    One from the marketplace has to be *expected*, a name and version. Code that isn't signed also needs *trusted*:
    the yes of whoever adds it. Raises Refused."""
    if needs.room() < 3 * MOST:
        raise Refused(_("There isn't enough room left on the disk."))
    installed.root().mkdir(parents=True, exist_ok=True)
    coming = Path(tempfile.mkdtemp(prefix=".coming-", dir=installed.root()))
    try:
        try:
            section, spec = _unpack(content, coming)
        except BadFile as exc:
            raise Refused(str(exc)) from exc
        key = spec["package"]
        try:
            spec, locale = checking.look(coming / section / key, section)
        except checking.Problems as exc:
            raise Refused(_("This package can't be used."), exc.found) from exc
        if installed.number(spec.get("hoardstuff", "0.0.0")) > installed.number(VERSION):
            raise Refused(_("It needs HoardStuff %s or later. Update HoardStuff first.") % spec["hoardstuff"])
        try:
            signing.check_package(coming, section, key, spec["version"])
            origin = "signed"
        except signing.NotSigned as exc:
            origin = "own"
            if expected or (coming / signing.SIGNED).exists():
                log.warning("the package %s was refused: %s", key, exc)
                raise Refused(_("This file was changed since the marketplace signed it, so it isn't used.")) from exc
        if expected and (key, spec["version"]) != expected:
            raise Refused(_("Another package came than the one that was asked for."))
        if origin == "own":
            _refuse_own(section, spec, trusted)
        coming.chmod(0o755)  # what mkdtemp makes is only for its owner
        code_alone = origin == "own" and section in installed.HOLDS_CODE
        installed.add(coming, section, key, spec["version"], code_alone=code_alone)
        return packages.Package(spec, locale, None, section, origin)
    finally:
        shutil.rmtree(coming, ignore_errors=True)


def _refuse_own(section: str, spec: dict, trusted: bool) -> None:
    key = spec["package"]
    there = packages.EVERY.get(key)
    if there and there.origin != "own" or key in listing.latest().packages:
        raise Refused(_("The marketplace has a package called “%s” already. Give this one another name.") % key)
    if section == "collections" and "of" in spec:
        type_ = packages.EVERY.get(spec["of"])
        if wrong := checking.beside_its_type(spec, type_ and type_.spec):
            raise Refused(_("This package can't be used."), wrong)
    if section in installed.HOLDS_CODE:
        if not installed.allows_unsigned():
            raise Refused(_("It holds code, and the marketplace didn't sign it. This server doesn't allow that."))
        if not trusted:
            raise Refused(_("It holds code that nobody checked. Tick that you trust it, if you do."))


def from_marketplace(key: str, number: str = "") -> packages.Package:
    """Gets a package from the marketplace: that version, or the newest that works here."""
    listed = listing.latest().packages.get(key)
    if not listed:
        raise Refused(_("The marketplace doesn't have that."))
    version = next((one for one in listed.versions if one.number == number), None) if number else listed.newest
    if not version or not version.fits:
        raise Refused(_("It needs a newer HoardStuff. Update HoardStuff first."))
    return take(listing.download(version.address, MOST), expected=(key, version.number))
