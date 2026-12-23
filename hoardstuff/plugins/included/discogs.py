import re

from django.utils.translation import gettext_lazy as _

from hoardstuff.plugins import Plugin, Record, filled, rating, read_rows, whole, year

GRADES = [  # Discogs' grades, best first
    ("new", ("mint (m)",)),
    ("fine", ("near mint",)),
    ("good", ("very good",)),
    ("worn", ("good", "fair")),
    ("damaged", ("poor",)),
]


class Discogs(Plugin):
    key, name, kinds = "discogs", "Discogs", ("music",)
    about = _("Your collection, with its folders and grades.")
    file_help = _("On your Collection page: the settings at the top right, then Export my collection.")

    def recognises(self, file):
        return file.has("Artist", "Title", "release_id")

    def read_file(self, file):
        return read_rows(self.key, file, record_of)


def record_of(row: dict, line: int) -> Record:
    form = row.get("Format", "")
    grade = row.get("Collection Media Condition", "").lower()
    sleeve = row.get("Collection Sleeve Condition", "")
    notes = [row.get("Collection Notes", ""), f"Sleeve: {sleeve}" if sleeve else ""]
    return Record(
        title=row["Title"],
        line=line,
        # Artists who share a name are told apart by a number: "Nirvana (2)".
        maker=re.sub(r"\s\(\d+\)(?=,|$)", "", row["Artist"]),
        year=year(row.get("Released", "")),
        data=filled(
            format=music_format(form),
            label=row.get("Label", ""),
            catalogue_number=row.get("Catalog#", ""),
            discs=whole(match[1]) if (match := re.match(r"(\d+)\s*x", form)) else None,
        ),
        group=row.get("CollectionFolder", ""),
        owned=True,
        condition=next((value for value, words in GRADES if any(word in grade for word in words)), ""),
        notes="\n".join(note for note in notes if note),
        rating=rating(row.get("Rating", "")),
        source_id=row["release_id"],
    )


def music_format(value: str) -> str:
    value = value.lower()
    names = [('7" single', '7"'), ("LP", "lp"), ("LP", '12"'), ("LP", '10"'), ("LP", "vinyl"), ("CD", "cd")]
    names += [("Cassette", "cass"), ("Digital", "file"), ("Digital", "digital")]
    return next((name for name, word in names if word in value), "")
