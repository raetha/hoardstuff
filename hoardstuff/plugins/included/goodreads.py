import re

from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from hoardstuff.plugins import (
    BOOK_STATUSES,
    BadFile,
    Plugin,
    Read,
    Record,
    book_format,
    day,
    filled,
    identifier,
    listed,
    plain,
    rating,
    read_rows,
    whole,
    year,
)  # fmt: skip


def split_series(title: str) -> tuple[str, str, str]:
    """Goodreads writes "Dune (Dune Chronicles, #1)", with any further series after a semicolon."""
    match = re.fullmatch(r"(.+?)\s*\(([^()]+?),?\s*#([\d.–-]+)(?:;[^()]*)?\)", title)
    return match.groups() if match else (title, "", "")


class Goodreads(Plugin):
    key, name, kinds = "goodreads", "Goodreads", ("books",)
    about = _("Your shelves, ratings and reviews. Goodreads lets no other app sync, or see how far you are in a book.")
    file_help = _("On a computer: My Books, then Import and export, then Export Library.")

    def recognises(self, file):
        return _is_personal_data(file) or file.has("Book Id", "Title", "Exclusive Shelf")

    def read_file(self, file):
        if _is_personal_data(file):
            raise BadFile(
                gettext(
                    "This is the copy of your personal data from Goodreads. It names your books without their authors "
                    "or ISBNs, so they can't be told apart. Get the other file: on a computer, open My Books, then "
                    "Import and export, then Export Library."
                )
            )
        return read_rows(self.key, file, record_of)


def _is_personal_data(file) -> bool:
    """What Goodreads sends when someone asks for all their data: a zip of zips, with JSON in each."""
    if file.is_zip:
        return bool({"shelvings.zip", "shelvings.json"} & {name.rpartition("/")[2] for name in file.names})
    start = file.content[:2000]
    return start.lstrip().startswith(b"[") and b'"explanation"' in start and b'"read_status"' in start


def record_of(row: dict, line: int) -> Record:
    title, series, number = split_series(row["Title"])
    shelf = row["Exclusive Shelf"]
    copies = whole(row.get("Owned Copies", "")) or 0
    finished = day(row.get("Date Read", ""))
    makers = [row.get("Author", ""), *listed(row.get("Additional Authors", ""))]
    return Record(
        title=title,
        line=line,
        maker=", ".join(re.sub(r"\s+", " ", maker) for maker in makers if maker),
        year=year(row.get("Original Publication Year", "")) or year(row.get("Year Published", "")),
        identifier=identifier(row.get("ISBN13") or row.get("ISBN", "")) or "",
        series=series,
        series_number=number,
        data=filled(
            format=book_format(row.get("Binding", "")),
            file=next((name for name in ("Kindle", "Audible") if name in row.get("Binding", "")), ""),
            publisher=row.get("Publisher", ""),
            published=row.get("Year Published", ""),
            pages=whole(row.get("Number of Pages", "")),
        ),
        group=shelf,
        # Few people fill this in, so none doesn't mean that they don't have it.
        owned=True if copies else None,
        copies=copies or 1,
        acquired_on=day(row.get("Original Purchase Date", "")),
        store=row.get("Original Purchase Location", ""),
        notes=plain(row.get("Private Notes", "")),
        tags=[tag for tag in listed(row.get("Bookshelves", "")) if tag != shelf],
        status=BOOK_STATUSES.get(shelf),
        reads=[Read(finished=finished)] if finished else [],
        read_count=whole(row.get("Read Count", "")) or 0,
        rating=rating(row.get("My Rating", "")),
        review=plain(row.get("My Review", "")),
        source_id=row["Book Id"],
    )
