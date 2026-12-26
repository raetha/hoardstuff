"""Writing what gather.py found. JSON and YAML hold all of it. CSV and XLSX have a row for each thing."""

import csv
import io
import json
import re
import time
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime

import xlsxwriter
import yaml
from django.core.files.storage import default_storage
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _

from hoardstuff.inventory import details
from hoardstuff.inventory.models import Item

CONDITIONS = dict(Item.Condition.choices)
PIECE = 1024 * 1024  # of a file, in memory at a time
LONGEST_CELL = 32_767  # Excel's limit
FIRST_DAY = date(1900, 3, 1)  # Excel has no earlier dates that every program agrees on


@dataclass(frozen=True)
class Column:
    heading: str
    kind: str
    names: tuple[str, ...]  # where its value is in a thing

    def value(self, thing: dict):
        found = thing
        for name in self.names:
            found = found.get(name) if isinstance(found, dict) else None
        match self.kind:
            case "person":
                return found or "Everyone's"
            case "tick":
                return "Yes" if found else None
            case "place":
                return " > ".join(found) if found else None
            case "loans":
                return ", ".join(loan["to"] for loan in found or [] if "returned_on" not in loan) or None
            case "tags":
                return ", ".join(tag["code"] for tag in found or []) or None
            case "goes with":
                return ", ".join(one["title"] for one in found or [] if "apart" not in one) or None
            case "pictures":
                return ", ".join(picture["file"] for picture in found or [] if "file" in picture) or None
            case "date":
                return _parsed(date, found)
            case "time":
                return _parsed(datetime, found)
        if self.names == ("condition",):
            return CONDITIONS.get(found)
        if self.names == ("gone", "how"):
            return dict(Item.Gone.choices).get(found)
        return ", ".join(found) if isinstance(found, list) else found


def _parsed(kind, text):
    """A field's date may be anything that was typed before it was one."""
    try:
        return kind.fromisoformat(text) if text else None
    except ValueError:
        return text


# The headings in a file are the same in every language, so that a file can be read back.
# not shown from here
YOURS = [  # what whoever exports it makes of a thing
    Column("My status", "text", ("yours", "status_name")),
    Column("My rating", "number", ("yours", "rating")),
    Column("My review", "long", ("yours", "review")),
    Column("Last started", "date", ("yours", "last", "started")),
    Column("Last finished", "date", ("yours", "last", "finished")),
    Column("My lists", "list", ("yours", "lists")),
    Column("Pages read", "number", ("yours", "pages_read")),
]
GONE = [
    Column("Sold, given away or lost", "text", ("gone", "how")),
    Column("When it went", "date", ("gone", "on")),
    Column("Who has it now", "text", ("gone", "to")),
    Column("Got for it", "money", ("gone", "got")),
]
MARKET = [
    Column("Market price each", "money", ("market_price", "each")),
    Column("Market price from", "text", ("market_price", "source")),
    Column("Market price found", "time", ("market_price", "found_at")),
]
REST = [
    Column("In the box set", "text", ("box", "title")),
    Column("Added", "time", ("added_at",)),
    Column("Added by", "text", ("added_by",)),
    Column("Last changed", "time", ("changed_at",)),
    Column("Details from", "text", ("source", "name")),
    Column("Number there", "text", ("source", "id")),
    Column("Page there", "text", ("source", "url")),
    Column("HoardStuff number", "number", ("id",)),
]
# shown again


def columns_of(shelf: dict, *, pictures: bool, papers: bool) -> list[Column]:
    """A column for every field, people's own included, each with a heading of its own."""
    found = [
        Column(
            f"{field['label']} ({field['unit']})" if "unit" in field else field["label"],
            field["kind"],
            tuple(field["name"].split(".", 1)),
        )
        for field in shelf["fields"]
    ]
    if any("market_price" in thing for thing in shelf["items"]):
        found += MARKET
    if any("yours" in thing for thing in shelf["items"]):
        found += YOURS
    if any("gone" in thing for thing in shelf["items"]):
        found += GONE
    if any("loans" in thing for thing in shelf["items"]):
        found.append(Column("Lent to", "loans", ("loans",)))  # not shown
    if any("goes_with" in thing for thing in shelf["items"]):
        found.append(Column("Goes with", "goes with", ("goes_with",)))  # not shown
    if any("tags" in thing for thing in shelf["items"]):
        found.append(Column("Tags", "tags", ("tags",)))  # not shown
    found += REST
    if pictures:
        found.append(Column("Pictures", "pictures", ("pictures",)))
    if papers:
        found.append(Column("Files", "pictures", ("files",)))
    # HoardStuff's own headings stay as they are, so that the file can be read back in.
    own = {field["name"] for field in shelf["fields"] if "added_by_owner" in field}
    taken = {column.heading.lower() for column in found if ".".join(column.names) not in own}
    named = []
    for column in found:
        if ".".join(column.names) in own:
            heading = _unused(column.heading, taken)
            column = Column(heading, column.kind, column.names)
        named.append(column)
    return named


def _unused(name: str, taken: set[str], longest: int = 1000) -> str:
    """The name, with a number after it if it is taken. Adds it to those *taken*."""
    found, number = name[:longest], 1
    while found.lower() in taken:
        number += 1
        after = f" ({number})"
        found = name[: longest - len(after)] + after
    taken.add(found.lower())
    return found


# ---- each format: a document as [(file name, content)]


def as_json(export, name: str) -> list[tuple[str, bytes]]:
    return [(f"{name}.json", json.dumps(export.document, ensure_ascii=False, indent=2).encode())]


class _Dumper(getattr(yaml, "CSafeDumper", yaml.SafeDumper)):
    def ignore_aliases(self, data):
        return True


def _text(dumper, text: str):
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style="|" if "\n" in text else None)


_Dumper.add_representer(str, _text)


def as_yaml(export, name: str) -> list[tuple[str, bytes]]:
    text = yaml.dump(export.document, Dumper=_Dumper, allow_unicode=True, sort_keys=False, width=1000)
    return [(f"{name}.yaml", text.encode())]


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    text = str(value)
    # A spreadsheet runs a cell that starts like this as a formula, and someone else may have typed it.
    return f"'{text}" if isinstance(value, str) and text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


def as_csv(export, name: str) -> list[tuple[str, bytes]]:
    found, taken = [], set()
    shelves = export.document["collections"]
    for shelf in shelves:
        columns = columns_of(shelf, pictures=export.pictures, papers=export.papers)
        out = io.StringIO(newline="")
        writer = csv.writer(out)
        writer.writerow([_cell(column.heading) for column in columns])
        writer.writerows([_cell(column.value(thing)) for column in columns] for thing in shelf["items"])
        file = name if len(shelves) == 1 else _unused(slugify(shelf["name"]) or "collection", taken)
        found.append((f"{file}.csv", out.getvalue().encode("utf-8-sig")))  # without its mark, Excel garbles accents
    return found


def _sheet_name(name: str, taken: set[str]) -> str:
    """Excel allows 31 letters, some signs nowhere, and keeps "History" for itself."""
    name = re.sub(r"[\[\]:*?/\\\x00-\x1f]", " ", name).strip(" '") or "Collection"
    return _unused("History collection" if name.lower() == "history" else name, taken, 31).rstrip(" '")


def as_xlsx(export, name: str) -> list[tuple[str, bytes]]:
    out = io.BytesIO()
    # Kept in memory, since /tmp in the container is memory too.
    book = xlsxwriter.Workbook(out, {"in_memory": True})
    heading = book.add_format({"bold": True, "bottom": 1})
    looks = {
        "date": book.add_format({"num_format": "yyyy-mm-dd"}),
        "time": book.add_format({"num_format": "yyyy-mm-dd hh:mm"}),
        "money": book.add_format({"num_format": "#,##0.00"}),
    }
    taken: set[str] = set()
    for shelf in export.document["collections"]:
        sheet = book.add_worksheet(_sheet_name(shelf["name"], taken))
        columns = columns_of(shelf, pictures=export.pictures, papers=export.papers)
        for x, column in enumerate(columns):
            widest = len(column.heading)
            sheet.write_string(0, x, column.heading, heading)
            for y, thing in enumerate(shelf["items"], 1):
                value = column.value(thing)
                widest = max(widest, len(_cell(value)) if value is not None else 0)
                _write(sheet, y, x, value, looks.get(column.kind))
            sheet.set_column(x, x, min(widest + 2, 45))
        sheet.freeze_panes(1, 1)
        sheet.autofilter(0, 0, max(len(shelf["items"]), 1), len(columns) - 1)
    book.close()
    return [(f"{name}.xlsx", out.getvalue())]


def _write(sheet, y: int, x: int, value, look) -> None:
    if value is None:
        return
    if isinstance(value, datetime):
        value = value.replace(tzinfo=None)  # Excel has no time zones. This is the server's own time.
    if isinstance(value, date) and (value.date() if isinstance(value, datetime) else value) >= FIRST_DAY:
        sheet.write_datetime(y, x, value, look)
    elif isinstance(value, (int, float)):
        sheet.write_number(y, x, value, look)
    else:
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", str(value))
        sheet.write_string(y, x, text if len(text) <= LONGEST_CELL else f"{text[: LONGEST_CELL - 1]}…")


# ---- Goodreads' own list, which nearly every other book tracker takes in

# not shown from here
GOODREADS = (
    "Book Id", "Title", "Author", "Author l-f", "Additional Authors", "ISBN", "ISBN13", "My Rating", "Average Rating",
    "Publisher", "Binding", "Number of Pages", "Year Published", "Original Publication Year", "Date Read",
    "Date Added", "Bookshelves", "Bookshelves with positions", "Exclusive Shelf", "My Review", "Spoiler",
    "Private Notes", "Read Count", "Owned Copies",
)  # fmt: skip
# shown again
SHELVES = {"read": "read", "reading": "currently-reading", "wanted": "to-read", "stopped": "did-not-finish"}
BINDINGS = {"Ebook": "ebook", "Audiobook": "Audiobook"}


def as_goodreads(export, name: str) -> list[tuple[str, bytes]]:
    """The books of all the collections in one list, or nothing when there are none."""
    books = [
        thing
        for shelf in export.document["collections"]
        if shelf["type"].get("lookup") == "books"
        for thing in shelf["items"]
    ]
    if not books:
        return []
    books = _counted(books, str(export.user))
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, GOODREADS, restval="")
    writer.writeheader()
    for book in books:
        # Its two numbers are written as a formula, as Goodreads does, so that Excel keeps every digit.
        writer.writerow({key: value if key.startswith("ISBN") else _cell(value) for key, value in _goodreads(book)})
    return [(f"{name}-goodreads.csv", out.getvalue().encode())]


def _counted(books: list[dict], user: str) -> list[dict]:
    """Each ISBN once, since other trackers keep one row for it: with all the copies that are this person's or
    everyone's, and none for a book that is only someone else's."""
    found = {}
    for book in books:
        own = book["copies"] if book["owner"] in (user, None) and "gone" not in book else 0
        number = book.get("identifier", "")
        key = number if re.fullmatch(r"97[89][0-9]{10}", number) else book["id"]
        if key not in found:
            found[key] = {**book, "copies": own}
            continue
        first = found[key]
        # What they said about any of the copies counts, and their own copy's details before someone else's.
        better = {**book, "copies": first["copies"]} if own and not first["copies"] else first
        yours = first.get("yours") or book.get("yours")
        found[key] = {**better, "copies": first["copies"] + own, **({"yours": yours} if yours else {})}
    return list(found.values())


def _goodreads(book: dict):
    own, yours = book.get("details", {}), book.get("yours", {})
    title = book["title"]
    if series := book.get("series"):
        title += f" ({series}, #{book['series_number']})" if "series_number" in book else f" ({series})"
    first, *others = details.split(book.get("maker", "")) or [""]
    number = book.get("identifier", "")
    printed = re.search(r"\d{4}", str(own.get("published", "")))
    finished = yours.get("last", {}).get("finished", "")
    yield from {
        "Title": title,
        "Author": first,
        "Additional Authors": ", ".join(others),
        "ISBN": f'="{number if re.fullmatch(r"[0-9]{9}[0-9X]", number) else ""}"',
        "ISBN13": f'="{number if re.fullmatch(r"97[89][0-9]{10}", number) else ""}"',
        "My Rating": round(yours.get("rating", 0)),
        "Publisher": own.get("publisher", ""),
        "Binding": BINDINGS.get(own.get("format"), own.get("format", "")),
        "Number of Pages": own.get("pages", ""),
        "Year Published": printed[0] if printed else "",
        "Original Publication Year": book.get("year", ""),
        "Date Read": finished.replace("-", "/"),
        "Date Added": book["added_at"][:10].replace("-", "/"),
        "Exclusive Shelf": SHELVES.get(yours.get("status"), "to-read"),
        "My Review": yours.get("review", ""),
        "Private Notes": book.get("notes", ""),
        "Read Count": yours.get("times", 1 if finished else 0),
        "Owned Copies": book["copies"],
    }.items()


# ---- one file to download


@dataclass(frozen=True)
class Format:
    name: str
    about: str
    write: object
    mime: str


FORMATS = {
    "xlsx": Format(
        _("Excel (XLSX)"), _("A sheet for each collection, with a row for each thing."), as_xlsx,
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ),
    "csv": Format("CSV", _("The same rows as plain text, for any spreadsheet or tracker."), as_csv, "text/csv"),
    "json": Format(
        "JSON", _("Everything, also the history and what each source says. HoardStuff can read it back in."), as_json,
        "application/ld+json",
    ),
    "yaml": Format("YAML", _("The same as JSON, and easier to read yourself."), as_yaml, "application/yaml"),
    "goodreads": Format(
        _("Goodreads list"), _("Only books, in the form that most book trackers take in: The StoryGraph, LibraryThing, "
        "Hardcover, BookWyrm. A book without a reading status goes to “to-read”."), as_goodreads, "text/csv",
    ),
}  # fmt: skip


class _Pipe:
    """Takes what a zip file writes, to send it on before the whole is there."""

    def __init__(self):
        self.waiting: list[bytes] = []

    def write(self, data) -> int:
        self.waiting.append(bytes(data))
        return len(data)

    def flush(self):
        pass

    def take(self) -> bytes:
        found, self.waiting = b"".join(self.waiting), []
        return found


def zipped(written: list[tuple[str, bytes]], files: dict[str, str]) -> Iterator[bytes]:
    """A zip file, piece by piece: thousands of pictures don't fit in memory."""
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w", zipfile.ZIP_DEFLATED) as whole:
        for name, content in written:
            whole.writestr(name, content)
            yield pipe.take()
        for name, path in files.items():
            try:
                stored = default_storage.open(path)
            except FileNotFoundError:  # removed since the export began
                continue
            with stored, whole.open(zipfile.ZipInfo(name, time.localtime()[:6]), "w") as out:
                while some := stored.read(PIECE):
                    out.write(some)
                    yield pipe.take()
            yield pipe.take()
    yield pipe.take()
