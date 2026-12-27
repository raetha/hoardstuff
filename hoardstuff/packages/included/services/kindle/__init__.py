import re

from hoardstuff.plugins import (
    Plugin,
    Record,
    Status,
    number_comic,
    read_rows,
)
from hoardstuff.plugins import gettext_lazy as _

OWNED = {"Purchase", "Free"}
LISTS = {"Comic": "Comics", "Ebook": "Ebooks"}


class Kindle(Plugin):
    """The list that a script by Responsive Muse makes in Kindle's web reader. Amazon has no export of its own."""

    key, name, kinds = "kindle", "Kindle and ComiXology", ("comics", "books")
    about = _("Your Kindle comics or books. What was in ComiXology is in Kindle now.")
    file_help = _("Amazon has no export. The guide says how to make a list in your browser.")

    def recognises(self, file):
        return file.has("Title", "Author", "Acquired as", "Type", "ASIN")

    def read_file(self, file):
        return read_rows(self.key, file, record_of)


def record_of(row: dict, line: int) -> Record:
    comic, got = row["Type"] == "Comic", row["Acquired as"]
    title, makers = row["Title"], names(row["Author"])
    record = Record(
        title=title,
        line=line,
        # The writer mostly comes first. Who else is an artist, it doesn't say.
        maker=", ".join(makers[:1] if comic else makers),
        kind="comics" if comic else "books",
        data={"format": "Digital" if comic else "Ebook", "file": "Kindle"},
        group=f"{LISTS.get(row['Type'], row['Type'].capitalize() or 'Others')}: {got.lower() or 'not said'}",
        owned=got in OWNED,
        source_id=row["ASIN"],
        amazon=row["ASIN"],
    )
    if (read := re.fullmatch(r"(\d+)%", row.get("Read", ""))) and int(read[1]):
        record.status = Status.READ if int(read[1]) >= 100 else Status.READING
        record.read_count = 1 if record.status == Status.READ else 0
    if comic:
        number_comic(record)
    return record


def names(text: str) -> list[str]:
    """Kindle has "Vaughan, Brian K.:Staples, Fiona", which that script may join with an &."""
    found = [name.strip() for name in re.split(r":| & |;", text) if name.strip()]
    return [" ".join(reversed(name.split(", "))) if name.count(", ") == 1 else name for name in found]
