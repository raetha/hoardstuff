from django.utils.translation import gettext_lazy as _

from hoardstuff.plugins import (
    Plugin,
    Read,
    Record,
    Status,
    amount,
    comic_format,
    comic_title,
    comics_in,
    day,
    day_form,
    filled,
    identifier,
    rating,
    read_rows,
    series_name,
    whole,
    year,
)  # fmt: skip

DATES = ("Release Date", "Purchase Date", "Read Date")


class ClzComics(Plugin):
    """The columns are those its users describe: people choose which of them go in the file."""

    key, name, kinds = "clz-comics", "CLZ Comics", ("comics",)
    about = _("Your comics, with grades, boxes and what you paid.")
    file_help = _("At CLZ Cloud or in CLZ Comics Web: the menu, then Export to CSV/TXT, with every field ticked.")

    def recognises(self, file):
        return file.has("Series", "Issue", "Core ComicID")

    def read_file(self, file):
        rows = [row for _, row in file.table.rows]
        forms = {name: day_form([row.get(name, "") for row in rows]) for name in DATES}
        return read_rows(self.key, file, lambda row, line: record_of(row, line, forms))


def record_of(row: dict, line: int, forms: dict) -> Record:
    def on(name: str):
        return day(row.get(name, ""), forms[name])

    said = next(iter(comics_in(row["Series"])), None)  # it may have the year in it
    released, read = on("Release Date"), on("Read Date")
    form = comic_format(row.get("Format", ""))
    done = bool(read) or row.get("Read", "").lower() in ("yes", "true", "1", "read")
    cover = [row.get("Variant", ""), row.get("Variant Description", "")]
    return Record(
        title=comic_title(row["Series"], row["Issue"], form),
        line=line,
        year=released.year if released else year(row.get("Release Date", "")),
        identifier=identifier(row.get("Barcode", "")) or "",
        series=series_name(said.name, said.began) if said and said.began else row["Series"],
        series_number=row["Issue"],
        data=filled(
            format=form,
            edition=": ".join(part for part in cover if part),
            publisher=row.get("Publisher", ""),
            published=released.isoformat() if released else row.get("Release Date", ""),
            grade=row.get("Grade", ""),
            graded_by=row.get("Grading Company", ""),
            certificate_number=row.get("Slab Certification Number", ""),
        ),
        group=row.get("Collection Status", ""),
        copies=whole(row.get("Quantity", "")) or 1,
        location=row.get("Storage Box", ""),
        acquired_on=on("Purchase Date"),
        price=amount(row.get("Purchase Price", "")),
        store=row.get("Purchase Store", ""),
        signed=bool(row.get("Signed by")),
        signed_by=row.get("Signed by", ""),
        notes=row.get("Notes", ""),
        status=Status.READ if done else None,
        reads=[Read(finished=read)] if read else [],
        rating=rating(row.get("My Rating", "")),
        source_id=row["Core ComicID"],
    )
