"""The List view: a table with the details that say the most about each type of thing.

A type says which of its fields those are, with `column` on the field: True, or a heading that is shorter than its
label. One with `upto` shows a span, from its own value to that of the field it names. People choose it for the
fields they add. A column that no thing on the page has a value for is left out."""

from dataclasses import dataclass
from urllib.parse import urlencode

from django.utils.translation import gettext as _

from hoardstuff import clock

from . import seasons
from .wording import said

SEVERAL = 3  # values of a list to show, such as genres


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    number: bool = False
    named: bool = False  # its values say little without the heading, which a phone has no room for


@dataclass(frozen=True)
class Cell:
    column: Column
    text: str


def _columns(shelf) -> dict[Column, dict]:
    """What the List view shows of the things in this collection, with the field each column reads."""
    found = {}
    for field in shelf.fields:
        if not (heading := field.get("column")) or field["kind"] == "long":
            continue
        number, short = field["kind"] == "number", isinstance(heading, str)
        label = said(heading if short else field["label"], shelf.type)
        found[Column(field["key"], label, number, number or short or field["kind"] == "date")] = field
    return found


def _text(item, field: dict) -> str:
    value = item.data.get(field["key"])
    most = item.data.get(field["upto"]) if "upto" in field else None
    if field.get("spans"):
        return seasons.shown(seasons.read(item.data))
    if isinstance(value, list):
        return ", ".join(value[:SEVERAL]) + (", …" if len(value) > SEVERAL else "")
    if value in (None, ""):
        return _("Up to %(most)s") % {"most": most} if most else ""
    if most and most != value:
        value = f"{value}–{most}"
    value = said(value, item.collection.type) if field["kind"] == "choice" else value
    value = clock.day(value) if field["kind"] == "date" else value
    return f"{value} {said(field.get('unit', ''), item.collection.type)}".strip()


def fill(items) -> list[Column]:
    """Gives each thing its `cells`, and returns the columns they are in.

    It only reads fields that the thing's collection has for whoever looks, so what a public page leaves out stays
    out. Call private.withhold() first where some of it isn't for everyone who can open the collection."""
    shelves = {item.collection.pk: _columns(item.collection) for item in items}
    called = {said(item.collection.type.series_label, item.collection.type) for item in items}
    series = Column("series", called.pop() if len(called) == 1 else _("Series"))
    texts = []
    for item in items:
        found = {column: _text(item, field) for column, field in shelves[item.collection.pk].items()}
        texts.append(found | {series: f"{item.series} {item.series_number}".strip() if item.series else ""})
    # In the order of their type, with what people added after that.
    every = dict.fromkeys(column for columns in shelves.values() for column in columns) | {series: None}
    used = [column for column in every if any(found.get(column) for found in texts)]
    for item, found in zip(items, texts, strict=True):
        item.cells = [Cell(column, found.get(column, "")) for column in used]
    return used


def glance(item) -> list[Cell]:
    """What says the most about one thing, for the top of its page. A game's platform has a mark of its own there."""
    fill([item])
    marked = "platform" if item.look.machine else ""
    return [cell for cell in item.cells if cell.text and cell.column.key != marked]


def headings(request, kind, sort: str) -> list[dict]:
    """The columns that everything has. Each sorts by itself, with an empty *sort* when the order is fixed. *kind* is
    the type of all the things, or None when there are several."""
    maker = kind and said(kind.maker_label, kind) or _("Made by")
    kept = [(key, value) for key, value in request.GET.items() if key not in ("sort", "view", "page")]
    return [
        {
            "sort": key, "label": label, "number": key == "year", "on": key == sort,
            "href": f"?{urlencode([*kept, ('sort', key), ('view', 'list')])}" if sort else "",
        }
        for key, label in (("title", _("Title")), ("maker", maker), ("year", _("Year")))
    ]  # fmt: skip
