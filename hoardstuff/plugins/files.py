"""The files people upload, and reading the values in them."""

import csv
import gzip
import html
import io
import re
import zipfile
import zlib
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import cached_property
from xml.etree import ElementTree

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

LONGEST_VALUE = 2_000_000  # Python's own limit of 131,072 is shorter than some book reviews
TAGS = re.compile(r"</?(?:a|b|blockquote|div|em|i|li|ol|p|s|span|strong|u|ul)(?:\s[^<>]*)?>", re.IGNORECASE)

DAMAGED = gettext_lazy("This XML file is damaged. Try exporting it again.")


class BadFile(Exception):
    """The message is shown to the person."""


def xml_of(content: bytes) -> ElementTree.Element:
    """The outermost element of a short XML text. ValueError when it can't be read. For a file with a whole collection,
    see File.elements."""
    try:
        return ElementTree.fromstring(content)
    except (ElementTree.ParseError, LookupError) as exc:
        raise ValueError("this XML can't be read") from exc


def unpacked(content: bytes, most: int) -> bytes:
    """What was packed with gzip, or a little more than *most* bytes of it. ValueError when it is damaged."""
    try:
        with gzip.open(io.BytesIO(content)) as file:
            return file.read(most + 1)
    except (OSError, EOFError, zlib.error) as exc:
        raise ValueError("this can't be unpacked") from exc


def packed_lines(answer):
    """The lines of a long answer that is packed with gzip, one at a time."""
    yield from gzip.GzipFile(fileobj=answer.raw)


class _Listing:
    """A zip file while its list of contents is read. Python reads that at once, however long it says it is, and
    needs several times as much memory for it."""

    def __init__(self, file, most: int):
        self.file, self.most = file, most

    def read(self, size: int = -1) -> bytes:
        if self.most and size > self.most:
            raise zipfile.BadZipFile("its list of contents is too long")
        return self.file.read(size)

    def __getattr__(self, name):
        return getattr(self.file, name)


def open_zip(file, most_listed: int = 2 * 1024 * 1024) -> zipfile.ZipFile:
    """Opens a zip file that anyone may have made. Closing it leaves *file* open. BadFile when it can't be read, or
    when its list of contents takes more than *most_listed* bytes."""
    listing = _Listing(file, most_listed)
    try:
        opened = zipfile.ZipFile(listing)
    except (zipfile.BadZipFile, NotImplementedError, ValueError, OSError) as exc:
        raise BadFile(_("This file is damaged.")) from exc
    listing.most = 0
    return opened


@dataclass
class Table:
    headings: list[str]
    rows: list[tuple[int, dict[str, str]]]  # each with its line in the file


class File:
    """An uploaded file. Whether it is a table or XML shows from what is in it, not from its name."""

    def __init__(self, content: bytes):
        self.content = content

    @property
    def is_zip(self) -> bool:
        return self.content.startswith(b"PK\x03\x04")

    @cached_property
    def names(self) -> list[str]:
        """The files in a zip file, and nothing for any other."""
        return self._zip.namelist() if self.is_zip else []

    def inside(self, name: str, most: int = 10 * 1024 * 1024) -> bytes:
        """One file in a zip file, or b"" when it isn't there. Nothing is written to disk, and *most* bytes are
        unpacked however small the zip file is."""
        try:
            with self._zip.open(name) as member:
                content = member.read(most + 1)
        except KeyError:
            return b""
        except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError, OSError) as exc:
            raise BadFile(_("This file is damaged, or locked with a password.")) from exc
        if len(content) > most:
            raise BadFile(_("There is a file in this one that is far too big."))
        return content

    @cached_property
    def _zip(self) -> zipfile.ZipFile:
        return open_zip(io.BytesIO(self.content))

    @cached_property
    def root(self) -> str:
        """The name of the outermost element, or nothing when this isn't XML."""
        if self.is_zip:
            return ""
        start = self.content.lstrip(b"\xef\xbb\xbf \t\r\n")[:4]
        if not start.startswith(b"<") and start not in (b"\xff\xfe<\0", b"\xfe\xff\0<"):
            return ""
        try:
            return next(self._parsed())[1].tag
        except (ElementTree.ParseError, LookupError, ValueError) as exc:
            raise BadFile(DAMAGED) from exc

    @cached_property
    def table(self) -> Table:
        """The rows of a CSV or tab-separated file. Raises BadFile when it isn't one."""
        return open_table(self.content)

    def has(self, *headings: str) -> bool:
        """Whether this is a table with all of these headings."""
        return not self.is_zip and not self.root and set(headings) <= set(self.table.headings)

    def elements(self, tag: str):
        """Each *tag* right below the outermost element, or that one itself. An element is emptied once the
        next is asked for, since a big collection's file is far bigger than what is kept of it.

        Python's parser never fetches what a file refers to, and stops at text that grows out of proportion."""
        depth = 0
        wanted = 0 if self.root == tag else 1
        try:
            for event, element in self._parsed():
                if event == "start":
                    depth += 1
                    continue
                depth -= 1
                if depth == wanted and element.tag == tag:
                    yield element
                    element.clear()
        except (ElementTree.ParseError, LookupError, ValueError) as exc:
            raise BadFile(DAMAGED) from exc

    def _parsed(self):
        return ElementTree.iterparse(io.BytesIO(self.content), events=("start", "end"))


def decode(content: bytes) -> str:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    else:
        encodings = ["utf-8-sig", "cp1252"]
    for encoding in encodings:
        try:
            text = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\0" not in text:
            return text
    raise BadFile(_("This isn't a text file. Export your list as CSV, or as XML from DVD Profiler."))


def open_table(content: bytes) -> Table:
    text = decode(content)
    first = text.lstrip().partition("\n")[0]
    delimiter = max(",;\t", key=first.count)
    csv.field_size_limit(LONGEST_VALUE)
    lines = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    headings, rows = None, []
    try:
        for values in lines:
            values = [clean(value) for value in values]
            if not any(values):
                continue
            if headings is None:
                headings = values
            else:
                rows.append((lines.line_num, {h: v for h, v in zip(headings, values, strict=False) if h}))
    except csv.Error as exc:
        raise BadFile(_("The file can't be read past line %(line_num)s.") % {"line_num": lines.line_num}) from exc
    if not rows:
        raise BadFile(_("There is nothing in this file below its headings."))
    return Table([h for h in headings if h], rows)


def clean(value: str) -> str:
    """Without the ="..." some trackers put around numbers to stop Excel from changing them."""
    value = value.strip()
    wrapped = re.fullmatch(r'="?(.*?)"?', value, re.DOTALL) if value.startswith('="') else None
    return wrapped[1].strip() if wrapped else value


def plain(value: str) -> str:
    """Text without the HTML some trackers keep in reviews. A lone < is left alone."""
    value = re.sub(r"<br\s*/?>|</p>", "\n", value, flags=re.IGNORECASE)
    value = TAGS.sub("", value)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(value)).strip()


def filled(**data) -> dict:
    return {key: value for key, value in data.items() if value not in (None, "", [])}


def listed(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def whole(value: str) -> int | None:
    match = re.match(r"\d+", value[:100].replace(",", ""))
    return int(match[0]) if match and len(match[0]) < 16 else None


def year(value) -> int | None:
    """The first year in a date or anything else."""
    match = re.search(r"\b(1\d{3}|20\d{2})\b", str(value or ""))
    return int(match[1]) if match else None


def amount(value: str) -> Decimal | None:
    """The number in a price, whichever way its decimals are written."""
    match = re.search(r"\d[\d.,\s']*", value)
    if not match:
        return None
    digits = re.sub(r"[\s']", "", match[0]).rstrip(".,")
    decimals = re.search(r"[.,](\d{1,2})$", digits)
    number = re.sub(r"[.,]", "", digits[: decimals.start()] if decimals else digits)
    try:
        return Decimal(f"{number or 0}.{decimals[1] if decimals else 0}").quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def rating(value: str, out_of: int = 5) -> Decimal | None:
    """A rating out of 5. Trackers write 0 for none."""
    try:
        number = Decimal(value) * 5 / out_of
    except InvalidOperation:
        return None
    return number.quantize(Decimal("0.01")) if number.is_finite() and 0 < number <= 5 else None


def day(value: str, form: str | None = None) -> date | None:
    """A date written year first, or as *form* says. Any time after it is ignored."""
    match = re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)", value)
    try:
        if match:
            return date(*map(int, match.groups()))
        return datetime.strptime(re.sub("[-.]", "/", value.partition(" ")[0]), form).date() if form else None
    except ValueError:
        return None


def day_form(values: list[str]) -> str | None:
    """Which way round a column writes its days and months, when its values can only mean one."""
    values = [value for value in values if value and not day(value)]
    fits = [form for form in ("%m/%d/%Y", "%d/%m/%Y") if values and all(day(value, form) for value in values)]
    return fits[0] if len(fits) == 1 else None
