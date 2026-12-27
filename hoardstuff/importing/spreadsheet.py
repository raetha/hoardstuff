"""Any other tracker's CSV: columns are recognised by what people usually call them."""

import re

from django.utils.translation import gettext as _

from hoardstuff import packages
from hoardstuff.inventory import features, identifiers
from hoardstuff.plugins import BadFile, Record, Result, amount, day, number_comic, plain, rating, whole, year
from hoardstuff.plugins.files import Table, day_form

# What a Record keeps outside data, with other names for it. Earlier names are preferred. A type's package can add some
# (called), and has those of its own details.
NAMES = {
    "title": ["title", "full title", "name", "item", "album", "movie", "game"],
    "maker": ["maker", "creator", "creators", "primary author", "author", "authors"],
    "year": ["year", "release year", "publication year", "movie release year", "released", "release date"],
    "identifier": [
        "isbn13",
        "isbn 13",
        "ean isbn13",
        "isbn",
        "barcode",
        "upc",
        "ean",
        "upc isbn10",
        "isbn10",
        "barcode or number",
    ],
    "series": ["series", "series name"],
    "series_number": ["series number", "number in series", "volume", "issue", "issue number"],
    "amazon": ["amazon page", "asin", "amazon asin"],
    "group": ["collection", "collections", "shelf", "folder", "list", "collection status"],
    "copies": ["copies", "quantity", "qty"],
    "location": ["location", "storage", "storage box", "place", "where it is"],
    "acquired_on": ["purchase date", "date purchased", "acquired", "acquired on", "bought on", "got it on"],
    "store": [
        "store",
        "purchase store",
        "purchase location",
        "purchase place",
        "bought at",
        "acquired from",
        "bought from",
    ],
    "price": ["purchase price", "price paid", "paid", "price"],
    "value": ["worth now", "current value", "market value", "estimated value", "value"],
    "valued_on": ["valued on", "value date", "appraisal date"],
    "notes": ["notes", "comments", "comment", "private comment"],
    "tags": ["tags", "my lists"],
    "rating": ["my rating", "rating"],
    "review": ["my review", "review"],
}


class NoTitle(BadFile):
    """Someone has to say which column holds the title."""

    def __init__(self, message: str, headings: list[str]):
        super().__init__(message)
        self.headings = headings


def simple(heading: str) -> str:
    heading = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", heading)  # PurchaseDate
    return re.sub(r"[^a-z0-9]+", " ", heading.lower()).strip()


def targets(kind: str) -> dict[str, list[str]]:
    """Everything a column can be for this kind of collection. data's fields are written data.<key>."""
    known = packages.about(kind)
    if not known:
        return NAMES
    label = simple(known.get("maker", ""))
    found = {**NAMES, "maker": [label, f"{label}s", *NAMES["maker"]]} if label else dict(NAMES)
    for target, names in known.get("called", {}).items():
        found[target] = [*names, *found[target]]
    for field in known["fields"]:
        if field["key"] not in found:
            with_unit = simple(f"{field['label']} {field.get('unit', '')}")  # as our own export writes it
            names = [simple(field["label"]), with_unit, simple(field["key"]), *field.get("called", [])]
            found[f"data.{field['key']}"] = names
    return found


def guess(headings: list[str], kind: str) -> dict[str, str]:
    by_name = {}
    for heading in headings:
        by_name.setdefault(simple(heading), heading)
    guessed = {}
    for target, names in targets(kind).items():
        heading = next((by_name[name] for name in names if name in by_name and by_name[name] not in guessed), None)
        if heading:
            guessed[heading] = target
    return guessed


def read_spreadsheet(table: Table, kind: str, columns: dict[str, str] | None = None) -> Result:
    known = targets(kind)
    if columns is None:
        columns = guess(table.headings, kind)
    columns = {heading: target for heading, target in columns.items() if heading in table.headings and target in known}
    if "title" not in columns.values():
        raise NoTitle(_("None of the columns looks like a title. Say below which one is."), table.headings)
    heading_of = {target: heading for heading, target in columns.items()}
    numbers = {f"data.{field['key']}" for field in packages.about(kind).get("fields", ()) if field["kind"] == "number"}
    dates = day_form([row.get(heading_of.get("acquired_on"), "") for _, row in table.rows])
    top = max((float(r) for r in _numbers(table, heading_of.get("rating"))), default=5)

    result = Result("spreadsheet", columns=columns, unused=[h for h in table.headings if h not in columns])
    for line, row in table.rows:
        value = {target: row.get(heading, "") for target, heading in heading_of.items()}
        # Our own export puts a ' before what a spreadsheet would take for a formula.
        value = {target: re.sub(r"^'(?=[=+\-@])", "", found) for target, found in value.items()}
        if not value["title"]:
            result.skipped.append(line)
            continue
        data = {
            target.removeprefix("data."): whole(found) if target in numbers else plain(found)
            for target, found in value.items()
            if target.startswith("data.")
        }
        result.records.append(
            Record(
                title=value["title"],
                line=line,
                maker=value.get("maker", ""),
                year=year(value.get("year", "")),
                identifier=identifiers.tidy(value.get("identifier", "")),
                amazon=value.get("amazon", ""),
                series=value.get("series", ""),
                series_number=value.get("series_number", ""),
                data={key: found for key, found in data.items() if found not in (None, "")},
                group=value.get("group", ""),
                copies=whole(value.get("copies", "")) or 1,
                location=value.get("location", ""),
                acquired_on=day(value.get("acquired_on", ""), dates),
                store=value.get("store", ""),
                price=amount(value.get("price", "")),
                value=amount(value.get("value", "")),
                valued_on=day(value.get("valued_on", ""), dates),
                notes=plain(value.get("notes", "")),
                tags=[tag.strip() for tag in re.split(r"[,;|]", value.get("tags", "")) if tag.strip()],
                rating=rating(value.get("rating", ""), out_of=5 if top <= 5 else 10),
                review=plain(value.get("review", "")),
            )
        )
        if features.of(kind, "").issues and not (value.get("series") or value.get("series_number")):
            number_comic(result.records[-1])
    return result


def _numbers(table: Table, heading: str | None) -> list[str]:
    return [row[heading] for _, row in table.rows if re.fullmatch(r"\d{1,3}(\.\d+)?", row.get(heading, ""))]
