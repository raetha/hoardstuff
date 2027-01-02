"""The packages that a backup carries: the types, themes, services and plugins that came later than HoardStuff.

Those with the marketplace's signature come back by themselves, since it is checked at each start before any code runs.
Plugins without one are code that anyone may have put in the backup. They only come back when this server allows such
code at all, and whoever puts the backup back says yes to them by name."""

import logging
import shutil
from pathlib import Path

from hoardstuff.packages import INCLUDED_VERSIONS, checking, installed, signing

log = logging.getLogger(__name__)
# What happens to the folder with plugins that aren't signed: it is left as it is here, since an older backup doesn't
# say what was in it, or it goes and that of the backup comes, or it only goes.
STAYS, COMES, GOES = "stays", "comes", "goes"


def _usable(folder: Path, section: str, key: str, version: str, *, signed: bool) -> dict | None:
    """What the package says, or None when it can't be used here."""
    try:
        installed.forget_compiled(folder)
        spec, _locale = installed.look(folder, section, key, version)
        if signed and section in installed.HOLDS_CODE:
            signing.check_package(folder, section, key, version)
        return spec
    except (signing.NotSigned, checking.Problems, OSError, ValueError, LookupError, TypeError) as error:
        log.warning("version %s of the package %s in the backup can't be used here: %s", version, key, error)
        return None


def _is_newer(key: str, version: str) -> bool:
    """Whether it would be used, and not the one that came with HoardStuff."""
    return key not in INCLUDED_VERSIONS or installed.number(version) > installed.number(INCLUDED_VERSIONS[key])


def look(work: Path, knows_code: bool) -> dict:
    """What there is to say about the packages in an unpacked backup. Takes away code that can't be asked about."""
    unsigned, code, unusable = work / installed.UNSIGNED, {}, []
    if not knows_code:
        shutil.rmtree(unsigned, ignore_errors=True)
    for key, versions in installed.there(work).items():
        for at, (section, version, folder) in enumerate(versions):
            signed = folder.parent != unsigned
            spec = _usable(folder, section, key, version, signed=signed)
            if spec and not signed:
                code[folder.name] = f"{spec['name']} {version} ({key})"
            elif not spec and at == 0 and _is_newer(key, version):
                unusable.append(f"{key} {version}")
    for path in list(unsigned.iterdir()) if unsigned.is_dir() else ():
        if path.name not in code:
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    return {
        "knows_code": knows_code, "code": sorted(code.values()), "code_allowed": installed.allows_unsigned(),
        "unusable": sorted(unusable),
    }  # fmt: skip


def of(found: dict, yes: bool) -> str:
    """What happens to plugins without a signature, by what is in the backup and whether someone said yes to those."""
    if not found.get("knows_code"):
        return STAYS
    return COMES if yes and found["code"] and installed.allows_unsigned() else GOES


def told(found: dict, yes: bool) -> list[str]:
    """The same for whoever typed the command, which is always in English."""
    lines = []
    if found["unusable"]:
        names = ", ".join(found["unusable"])
        lines.append(f"These packages in it can't be used here: {names}.")  # not shown
    if found["code"] and of(found, yes) != COMES:
        how = "add --unsigned-plugins-too" if found["code_allowed"] else "set HOARDSTUFF_UNSIGNED_PLUGINS first"
        names = ", ".join(found["code"])
        lines.append(f"These plugins in it aren't signed, and are left out: {names}.")  # not shown
        lines.append(f"To bring them back too, {how}.")  # not shown
    return lines
