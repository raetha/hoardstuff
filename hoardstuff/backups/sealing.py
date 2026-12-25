"""Tells whether a backup is still as it was made.

Each has a list of the files in it, with what each comes to (files.sha256, which `sha256sum -c` reads too), and a
seal over that list and backup.json. Only who has this server's key can make the seal, and the key is never in a
backup. So another server can see damage, but only this one can see that somebody changed something."""

import hashlib
import hmac
import json
import logging
import os
import secrets
from collections.abc import Callable
from pathlib import Path

from django.conf import settings
from django.utils.translation import gettext as _

from . import ABOUT, Failed

log = logging.getLogger(__name__)

LIST = "files.sha256"
KEY = "backup_key"  # in the data folder
AS_MADE, UNKNOWN, CHANGED = "as made", "unknown", "changed"


def _key() -> bytes:
    try:
        return (settings.DATA_DIR / KEY).read_bytes().strip()
    except FileNotFoundError:
        return b""


def _name_of(key: bytes) -> str:
    """Says which key a seal was made with, and nothing about the key."""
    return hashlib.sha256(b"hoardstuff: the name of a backup key" + key).hexdigest()[:16]


def _seal(key: bytes, about: dict, listed: bytes) -> str:
    said = json.dumps({name: value for name, value in about.items() if name != "seal"}, sort_keys=True).encode()
    return hmac.digest(key, said + b"\n" + hashlib.sha256(listed).digest(), hashlib.sha256).hex()


def _digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _line(name: str, digest: str) -> bytes:
    """As sha256sum writes it, which marks a name that would break the line."""
    plain = os.fsencode(name)
    safe = plain.replace(b"\\", b"\\\\").replace(b"\n", b"\\n").replace(b"\r", b"\\r")
    return (b"\\" if safe != plain else b"") + digest.encode() + b"  " + safe + b"\n"


def _read(listed: bytes) -> dict[str, str]:
    """What each file should come to, by name. HoardStuff's own files never need the mark, so others stay out."""
    lines = (line.partition(b"  ") for line in listed.split(b"\n") if line and not line.startswith(b"\\"))
    return {os.fsdecode(name): digest.decode("ascii", "replace") for digest, _gap, name in lines}


def _files(folder: Path) -> dict[str, Path]:
    found = {path.relative_to(folder).as_posix(): path for path in folder.rglob("*") if path.is_file()}
    return {name: path for name, path in sorted(found.items()) if name not in (ABOUT, LIST)}


def _known(before) -> dict[str, str]:
    """What the files in the backup before came to, if its list is as this server made it."""
    try:
        about, listed = json.loads((before.path / ABOUT).read_text()), (before.path / LIST).read_bytes()
    except OSError, ValueError:
        return {}
    key = _key()
    right = key and hmac.compare_digest(str(about.get("seal")).encode(), _seal(key, about, listed).encode())
    return _read(listed) if right else {}


def write_list(folder: Path, before=None) -> bytes:
    """Lists the files of a new backup. One that is shared with the backup *before* isn't read again, unless it was
    written to since."""
    known, lines = _known(before) if before else {}, []
    for name, path in _files(folder).items():
        digest = None
        if name in known:
            try:
                now = path.stat()
                if os.path.samestat(now, (before.path / name).stat()) and now.st_mtime < before.made.timestamp():
                    digest = known[name]
            except OSError:
                pass
        lines.append(_line(name, digest or _digest(path)))
    listed = b"".join(lines)
    (folder / LIST).write_bytes(listed)
    return listed


def sealed(about: dict, listed: bytes) -> dict:
    """What backup.json says, with the seal."""
    from hoardstuff.https.certificate import write

    if not (key := _key()):
        key = secrets.token_hex(32).encode()
        write(settings.DATA_DIR / KEY, key)
    about = {**about, "sealed_by": _name_of(key)}
    return {**about, "seal": _seal(key, about, listed)}


def check(folder: Path, wanted: Callable[[str], bool], *, changed_too: bool = False) -> str:
    """Compares unpacked files with their list, and takes away what isn't on it. Failed when something differs,
    unless *changed_too*. *wanted* says which files on the list were unpacked at all."""
    about, key = json.loads((folder / ABOUT).read_text()), _key()
    ours = bool(key) and about.get("sealed_by") == _name_of(key)
    try:
        listed = (folder / LIST).read_bytes()
    except FileNotFoundError:
        listed = None
    wrong = ""
    if ours and (
        listed is None or not hmac.compare_digest(str(about.get("seal")).encode(), _seal(key, about, listed).encode())
    ):
        wrong = ABOUT if listed is not None else LIST
    if listed is not None:
        should, there = _read(listed), _files(folder)
        for name, path in there.items():
            if name not in should:
                log.warning("%r isn't on the backup's list of files, and is left out", name)
                path.unlink()
        for name, digest in should.items():
            if not wrong and wanted(name) and (name not in there or _digest(there[name]) != digest):
                wrong = name
        (folder / LIST).unlink()
    if not wrong:
        return AS_MADE if ours else UNKNOWN
    if not changed_too:
        raise Failed(
            _("This backup isn't as HoardStuff made it: somebody changed it, or it is damaged. %(file)s is wrong.")
            % {"file": wrong}
        )
    return CHANGED
