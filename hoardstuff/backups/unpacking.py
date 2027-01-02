"""Unpacks a backup that someone sent. Anyone may have made it, so it only gets to write where a backup's files go."""

import os
import shutil
import zipfile
import zlib
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from django.utils.translation import gettext as _

from hoardstuff.plugins import BadFile
from hoardstuff.plugins.files import open_zip

from . import ABOUT, CHUNK, DATABASE, Failed, making, sealing

MOST_LISTED = 64 * 1024 * 1024  # bytes of names, which is some hundred thousand pictures
MOST_ABOUT = 64 * 1024
LOOK_EVERY = 64 * 1024 * 1024  # bytes between two looks at how much room is left


class Room:
    """Stops before the disk is full, whatever a file says about its size."""

    def __init__(self, where: Path):
        self.where, self.since = where, LOOK_EVERY

    def take(self, size: int) -> None:
        self.since += size
        if self.since >= LOOK_EVERY:
            if shutil.disk_usage(self.where).free < making.SPARE + LOOK_EVERY:
                raise Failed(_("There isn't enough room on the disk."))
            self.since = 0


def save(content: Iterable[bytes], path: Path) -> None:
    """Writes a new private file. Never through a link, or over one that is there."""
    room = Room(path.parent)
    with open(path, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
        for some in content:
            room.take(len(some))
            out.write(some)


def _not_a_backup() -> Failed:
    return Failed(_("This isn't a whole HoardStuff backup."))


def _top(names: list[str]) -> str:
    """The folder that everything is in. A backup that someone packed again may have none."""
    found = [name for name in names if PurePosixPath(name).name == ABOUT and name.count("/") <= 1]
    if len(found) != 1:
        raise _not_a_backup()
    return found[0].removesuffix(ABOUT)


def wanted(name: str) -> bool:
    """Whether a file in a backup is unpacked, by its name there."""
    top, _slash, rest = name.partition("/")
    if not rest and top in (DATABASE, ABOUT, sealing.LIST):
        return True
    if "__pycache__" in rest.split("/"):  # Python would run what is in there, whatever the code beside it says
        return False
    return making.comes_back(top) and not (top == "media" and rest.startswith("imports/"))


def _place(name: str) -> PurePosixPath | None:
    """Where a file goes, below the data folder. None when it doesn't belong in a backup."""
    parts = name.split("/")
    if "\\" in name or "\0" in name or any(part in ("", ".", "..") for part in parts):
        raise _not_a_backup()
    return PurePosixPath(*parts) if wanted(name) else None


def _content(packed: zipfile.ZipFile, one: zipfile.ZipInfo):
    # The others can take a lot of memory. HoardStuff only makes these.
    if one.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise _not_a_backup()
    with packed.open(one) as source:
        while some := source.read(CHUNK):
            yield some


def unpack(file: BinaryIO, into: Path) -> None:
    """Writes everything in the zip file as plain files, so a link in it is only a file with a name in it."""
    room = Room(into)
    try:
        with open_zip(file, MOST_LISTED) as packed:
            top = _top(packed.namelist())
            for one in packed.infolist():
                if one.is_dir() or not one.filename.startswith(top):
                    continue
                place = _place(one.filename.removeprefix(top))
                if place is None:
                    continue
                if place.name == ABOUT and len(place.parts) == 1 and one.file_size > MOST_ABOUT:
                    raise _not_a_backup()
                room.take(4096)  # a small file takes a block too
                target = into / place
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                save(_content(packed, one), target)
    except BadFile as error:
        raise Failed(str(error)) from error
    except (FileExistsError, NotADirectoryError) as error:  # two of the same name
        raise _not_a_backup() from error
    except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError) as error:
        raise Failed(_("This file is damaged.")) from error
