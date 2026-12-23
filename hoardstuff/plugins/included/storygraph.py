import re

from django.utils.translation import gettext_lazy as _

from hoardstuff.plugins import (
    BOOK_STATUSES,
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
)  # fmt: skip


class StoryGraph(Plugin):
    key, name, kinds = "storygraph", "StoryGraph", ("books",)
    about = _("Your books, with every time you read them.")
    file_help = _("Manage Account, then Export StoryGraph Library.")

    def recognises(self, file):
        return file.has("Title", "ISBN/UID", "Read Status")

    def read_file(self, file):
        return read_rows(self.key, file, record_of)


def record_of(row: dict, line: int) -> Record:
    # Several reads are separated by commas, and each is one day or a first and a last.
    reads = []
    for dates in listed(row.get("Dates Read", "")):
        found = [day(part) for part in re.findall(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", dates)]
        if found and all(found):
            reads.append(Read(found[0] if len(found) > 1 else None, found[-1]))
    last = day(row.get("Last Date Read", ""))
    status = row["Read Status"]
    # A book without an ISBN has StoryGraph's own number here.
    isbn = identifier(row["ISBN/UID"]) or ""
    return Record(
        title=row["Title"],
        line=line,
        maker=row.get("Authors", ""),
        identifier=isbn,
        data=filled(format=book_format(row.get("Format", ""))),
        group=status,
        owned=True if row.get("Owned?", "").lower() in ("yes", "true", "1") else None,
        tags=listed(row.get("Tags", "")),
        status=BOOK_STATUSES.get(status),
        reads=reads or ([Read(finished=last)] if last else []),
        read_count=whole(row.get("Read Count", "")) or 0,
        rating=rating(row.get("Star Rating", "")),
        review=plain(row.get("Review", "")),
        source_id=row["ISBN/UID"],
    )
