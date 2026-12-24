"""Reading a file that a HoardStuff exported (exporting/gather.py), for restoring.py to put back.

Anyone can write such a file by hand. So nothing in it is taken for what it should be: a value of the wrong kind
counts as missing, an address has to be one on the web, and what a source is asked by later is only plain signs."""

import json
import re
import zipfile
import zlib
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import BadFile
from hoardstuff.plugins.files import open_zip

NEWEST = 1  # the format_version this reads
MOST = 100 * 1024 * 1024  # bytes of the list itself, without pictures and files
MOST_LISTED = 16 * 1024 * 1024  # bytes of the list of what is in the zip file, enough for 150,000 pictures
MOST_MONEY = 10**8
MOST_WHOLE = 2**31 - 1
MARK = "hoardstuff-export"
DAMAGED = gettext_lazy("This export is damaged. Try exporting it again.")
_on_the_web = URLValidator(schemes=["http", "https"])
# What PostgreSQL can't keep, or no encoding can write.
_BROKEN = re.compile("[\0\ud800-\udfff]")


class NotAnExport(BadFile):
    """It is some other file."""


class Part:
    """An object in the file, asked for its values by name and by what they should be."""

    def __init__(self, found=None):
        self.found = found if isinstance(found, dict) else {}

    def __bool__(self) -> bool:
        return bool(self.found)

    def __contains__(self, name: str) -> bool:
        return name in self.found

    def raw(self, name: str):
        return self.found.get(name)

    def part(self, name: str) -> Part:
        return Part(self.found.get(name))

    def parts(self, name: str) -> list[Part]:
        found = self.found.get(name)
        return [Part(one) for one in found if isinstance(one, dict)] if isinstance(found, list) else []

    def text(self, name: str, longest: int = 100_000) -> str:
        found = self.found.get(name)
        return found.strip()[:longest].strip() if isinstance(found, str) else ""

    def words(self, name: str) -> list[str]:
        found = self.found.get(name)
        return [one for one in found if isinstance(one, str)] if isinstance(found, list) else []

    def true(self, name: str) -> bool:
        return self.found.get(name) is True

    def whole(self, name: str, most: int = MOST_WHOLE) -> int | None:
        """A number above 0."""
        found = self.found.get(name)
        return found if type(found) is int and 0 < found <= most else None

    def money(self, name: str, most: int = MOST_MONEY) -> Decimal | None:
        found = self.found.get(name)
        if type(found) not in (int, float):
            return None
        try:
            amount = Decimal(str(found)).quantize(Decimal("0.01"))
        except InvalidOperation:
            return None
        return amount if 0 <= amount < most else None

    def day(self, name: str) -> date | None:
        try:
            return date.fromisoformat(self.text(name, 10))
        except ValueError:
            return None

    def moment(self, name: str) -> datetime | None:
        try:
            found = datetime.fromisoformat(self.text(name, 40))
            if not 1900 < found.year < 2900:
                return None
            return timezone.make_aware(found) if timezone.is_naive(found) else found
        except ValueError, OverflowError:
            return None

    def address(self, name: str, longest: int = 500) -> str:
        """A page on the web, and nothing else that a browser could open."""
        found = self.found.get(name)
        if not isinstance(found, str) or len(found) > longest:
            return ""
        try:
            _on_the_web(found)
        except ValidationError:
            return ""
        return found

    def code(self, name: str, longest: int = 80) -> str:
        """The key of a service, or a thing's number there, which goes into what that service is asked."""
        found = self.found.get(name)
        plain = isinstance(found, str) and len(found) <= longest and re.fullmatch(r"[A-Za-z0-9._:@/+-]+", found)
        return found if plain and ".." not in found else ""


def _tidy(value):
    """The same without signs that can't be saved."""
    if isinstance(value, str):
        return _BROKEN.sub("", value)
    if isinstance(value, list):
        return [_tidy(one) for one in value]
    if isinstance(value, dict):
        return {_tidy(name): _tidy(one) for name, one in value.items()}
    if isinstance(value, int | float) and not abs(value) < 2**63:  # also what is no number at all
        return None
    return value


def _refuse(text: str):
    raise ValueError(text)  # NaN and Infinity, which JSON doesn't have


class Export:
    """An export on the disk: the JSON file, or the zip file with pictures and files beside it."""

    def __init__(self, path: Path):
        self.zip, self.beside = None, ""
        with path.open("rb") as file:
            start = file.read(200).lstrip(b"\xef\xbb\xbf \t\r\n")
        if start.startswith(b"PK\x03\x04"):
            content = self._from_zip(path)
        elif start.startswith(b"{"):
            if path.stat().st_size > MOST:
                raise NotAnExport(_("There is a file in this one that is far too big."))
            content = path.read_bytes()
        else:
            raise NotAnExport(
                _("This isn't an export from HoardStuff. Choose the JSON file, or the zip file it is in.")
            )
        if f'"{MARK}"'.encode() not in content[:100_000]:
            raise NotAnExport(
                _("This isn't an export from HoardStuff. Choose the JSON file, or the zip file it is in.")
            )
        try:
            found = _tidy(json.loads(content, parse_constant=_refuse))
        except (ValueError, RecursionError) as exc:
            raise BadFile(DAMAGED) from exc
        self.document = Part(found)
        if self.document.raw("format") != MARK or not isinstance(self.document.raw("format_version"), int):
            raise BadFile(DAMAGED)
        if self.document.raw("format_version") > NEWEST:
            raise BadFile(_("This export is from a newer HoardStuff. Update this one first."))
        self.shelves = self.document.parts("collections")

    def _from_zip(self, path: Path) -> bytes:
        self._file = path.open("rb")
        try:
            self.zip = open_zip(self._file, MOST_LISTED)
        except BadFile as exc:
            self._file.close()
            raise NotAnExport(str(exc)) from exc
        lists = [name for name in self.zip.namelist() if name.endswith(".json") and "__MACOSX" not in name]
        if len(lists) != 1:
            raise NotAnExport(
                _("This isn't an export from HoardStuff. Choose the JSON file, or the zip file it is in.")
            )
        self.beside = lists[0].rpartition("/")[0]  # some programs pack a folder around it all
        content = self.file(lists[0].rpartition("/")[2], MOST)
        if content is None:
            raise NotAnExport(_("There is a file in this one that is far too big."))
        return content

    def file(self, name: str, most: int) -> bytes | None:
        """What is beside the list under this name, or None. No more than *most* bytes are unpacked."""
        if not self.zip or not name:
            return None
        try:
            with self.zip.open(f"{self.beside}/{name}" if self.beside else name) as member:
                content = member.read(most + 1)
        except KeyError, zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError, OSError:
            return None
        return content if len(content) <= most else None

    def close(self) -> None:
        if self.zip:
            self.zip.close()
            self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()
