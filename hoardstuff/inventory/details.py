"""Every detail of a thing under one name, and whose word it is.

A detail's path is a column ("title") or a value the collection's fields add ("data.pages"). Forms,
history, import and export all use the list fields_of() gives.

An item's columns and data hold what is shown. Beside them, `synced` holds what its source last said, and
`edited` names the paths where someone's own value stands instead. A refresh changes the first and never
the second, and going back copies the source's value over."""

import re
from contextlib import contextmanager
from dataclasses import dataclass, replace
from dataclasses import field as one_field

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_noop as _

from hoardstuff import clock

from . import additions, amazon, history, identifiers, seasons, wording

LONGEST_TEXT = 500
NUMBER_IN = {wording.SERIES: _("Number in series"), wording.SET: _("Number in set")}


@dataclass(frozen=True)
class Field:
    path: str
    label: str  # in English, for `wording.said` to translate
    kind: str  # text, long, number, choice, date, list, money, tick or person
    part: str  # "thing" and "details" describe it, "own" was added by the collection's owner, "copy" is about yours
    options: tuple = ()
    unit: str = ""
    spans: bool = False  # the seasons of a series: see seasons.py
    private: bool = False  # only for its owner and the collection's managers: see private.py
    of: object = one_field(default=None, compare=False)  # the CollectionType, for what its words mean

    @property
    def called(self) -> str:
        """Its label in the language of whoever is looking."""
        return wording.said(self.label, self.of)

    @property
    def unit_called(self) -> str:
        return wording.said(self.unit, self.of)

    @property
    def key(self) -> str:
        return self.path.removeprefix("data.")

    def shown(self, value) -> str:
        """A value as text."""
        if value in (None, "", []):
            return ""
        if self.spans:
            return seasons.shown(value)
        text = ", ".join(value) if isinstance(value, list) else str(value)
        text = self.choice(text) if self.kind == "choice" else clock.day(text) if self.kind == "date" else text
        return f"{text} {self.unit_called}".strip()

    def choice(self, value: str) -> str:
        """One of its options."""
        return wording.said(value, self.of)

    @property
    def described(self) -> bool:
        """Whether it says what the thing is, and not what is noted about a copy. These are marked as someone's own
        word, and their history goes along in an export."""
        return self.part != "copy"


# Not among fields_of(), since it is a picture. It has a history all the same.
COVER = Field("cover", _("Cover"), "picture", "thing")
# Not among them either: only some of the people who see a thing may know where it is. See places.py.
PLACE = Field("place", _("Where it is"), "place", "copy")


def _thing(kind) -> list[Field]:
    return [
        Field("title", _("Title"), "text", "thing"),
        Field("maker", kind.maker_label or _("Made by"), "text", "thing"),
        Field("year", _("Year"), "number", "thing"),
        Field("identifier", _("Barcode or number"), "text", "thing"),
        Field("series", kind.series_label, "text", "thing"),
        Field("series_number", NUMBER_IN[kind.series_label], "text", "thing"),
        Field("amazon", _("Amazon page"), "text", "thing"),
    ]


def _copy(kind) -> list[Field]:
    from .models import Item

    signed = [Field("signed", _("Signed"), "tick", "copy"), Field("signed_by", _("Signed by"), "text", "copy")]
    return [
        Field("owner", _("Whose it is"), "person", "copy"),
        Field("condition", _("Condition"), "choice", "copy", tuple(Item.Condition.values)),
        Field("copies", _("Copies"), "number", "copy"),
        *(signed if kind.signable else []),
        Field("acquired_on", _("Got it on"), "date", "copy", private=True),
        Field("store", _("Bought from"), "text", "copy", private=True),
        Field("price", _("Paid"), "money", "copy", private=True),
        Field("value", _("Worth now"), "money", "copy", private=True),
        Field("valued_on", _("Valued on"), "date", "copy", private=True),
        Field("notes", _("Notes"), "long", "copy", private=True),
    ]


def of_every(kind) -> list[Field]:
    """The details that everything has, and those that aren't among fields_of()."""
    return [*_thing(kind), *_copy(kind), COVER, PLACE]


def fields_of(collection) -> list[Field]:
    """Every detail a thing in this collection can have, in the order to show them."""
    theirs = {spec["key"] for spec in collection.type.fields}
    details = [
        Field(
            f"data.{spec['key']}", spec["label"], spec["kind"], "details" if spec["key"] in theirs else "own",
            tuple(spec.get("options", ())), spec.get("unit", ""), bool(spec.get("spans")),
            bool(spec.get("private")),
        )
        for spec in collection.fields
    ]  # fmt: skip
    every = [*_thing(collection.type), *details, *_copy(collection.type)]
    return [replace(one, of=collection.type) for one in every]


# ---- values


def read(item, path: str):
    """The value, or None when there is none."""
    value = item.data.get(path[5:]) if path.startswith("data.") else getattr(item, path)
    return None if value in ("", []) else value


def write(item, path: str, value) -> None:
    if path.startswith("data."):
        item.data = {key: old for key, old in item.data.items() if key != path[5:]}
        if value not in (None, "", []):
            item.data[path[5:]] = value
    elif value is None and not item._meta.get_field(path).null:
        setattr(item, path, item._meta.get_field(path).get_default())
    else:
        setattr(item, path, value)


def split(text: str) -> list[str]:
    """The values in a text with commas between them. "King, Jr." stays one."""
    parts = re.split(r"[,;\n](?![^\S\n]{0,9}(?:Jr|Sr|II|III|IV|PhD|MD)\b)", text)
    return list(dict.fromkeys(part.strip() for part in parts if part.strip()))


def tidy(field: Field, value):
    """The value in the form it is kept in, or None when the field can't hold it."""
    if value in (None, "", []):
        return None
    if field.spans:
        try:
            return seasons.parse(value) or None
        except seasons.BadSeasons:
            return None
    match field.kind:
        case "number":
            try:
                number = float(value)
            except TypeError, ValueError, OverflowError:
                return None
            if not abs(number) < 2**53:  # also what is no number at all
                return None
            return int(number) if number.is_integer() else number
        case "choice":
            return value if value in field.options else None
        case "list":
            values = split(value) if isinstance(value, str) else [str(v).strip() for v in value]
            return list(dict.fromkeys(v for v in values if v)) or None
        case "long":
            return str(value).replace("\r\n", "\n").strip() or None
    text = str(value).strip()
    if field.path == "identifier":
        return identifiers.tidy(text)[:60] or None
    if field.path == "amazon":
        return amazon.parse(text) or None
    longest = {"title": 300, "maker": 300, "series": 200, "series_number": 20}.get(field.path, LONGEST_TEXT)
    return text[:longest].strip() or None


# ---- what a source says


def said_by(item, found) -> dict:
    """What a lookup result says, by path. Only for the type's own fields: people's added ones are theirs."""
    said = {}
    for field in fields_of(item.collection):
        if field.part not in ("thing", "details"):
            continue
        value = tidy(field, found.data.get(field.key) if field.part == "details" else getattr(found, field.path))
        if value is not None:
            said[field.path] = value
    return said


def take(item, found) -> None:
    """Fills a thing in from a lookup result, except where someone's own value stands.

    A detail the source has stopped giving stays as it was. The caller saves the item."""
    from . import spines

    said = said_by(item, found)
    if (item.source, item.source_id) != (found.source, found.source_id):
        # Another source: what only the old one said goes with it.
        for path in set(item.synced) - set(said) - set(item.edited) - {"cover"}:
            write(item, path, None)
        item.synced = {}
        spines.forget(item)
    elif item.identifier:
        # The number scanned from this very thing is surer than another one for the same work.
        said.pop("identifier", None)
    item.synced = {**item.synced, **said}
    # Where both say the same, nobody has a word of their own, as in keep_own(). A list often says what its source does.
    item.edited = [path for path in item.edited if path not in said or read(item, path) != said[path]]
    for path, value in said.items():
        if path not in item.edited:
            write(item, path, value)
    item.source, item.source_id, item.source_url = found.source, found.source_id[:80], found.source_url[:500]
    item.checked_at = timezone.now()
    item.extends = found.extends


# ---- changing things, with a history


def snapshot(item) -> dict:
    """What describes the thing now, by path."""
    paths = [field.path for field in fields_of(item.collection) if field.described]
    found = {path: read(item, path) for path in [*paths, "cover"]}
    return {path: value for path, value in found.items() if value is not None}


def differences(before: dict, after: dict) -> dict:
    """{path: [old, new]} for what changed."""
    paths = [*after, *(path for path in before if path not in after)]
    return {path: [before.get(path), after.get(path)] for path in paths if before.get(path) != after.get(path)}


def keep_own(item, changed) -> None:
    """Marks what someone changed as their own, unless it is what the source says anyway."""
    edited = set(item.edited)
    for path in set(changed) - {"cover"}:
        if read(item, path) == item.synced.get(path):
            edited.discard(path)
        else:
            edited.add(path)
    item.edited = sorted(edited)


def save(item, before: dict, *, by=None, source: str = "") -> None:
    """Saves a thing that was like *before*. See changing(). Being added isn't a change."""
    item.identifier = identifiers.tidy(item.identifier)
    changed, existed = differences(before, snapshot(item)), item.pk is not None
    if by:
        keep_own(item, changed)
    with transaction.atomic():
        item.save()
        if not existed:
            history.made(item)
        elif changed:
            history.described(item, changed, by=by, source=source)
            if changed.keys() & {"title", "data.format", "data.platform"}:
                additions.settle(item)  # now it may be known what it belongs with


@contextmanager
def changing(item, *, by=None, source: str = ""):
    """Saves a thing after the block, with what changed in its history.

    With *by*, what changed is that person's own word. Without, it came from the *source*."""
    before = snapshot(item)
    with transaction.atomic():
        yield item
        save(item, before, by=by, source=source)


def go_back(item, paths, *, by) -> None:
    """Drops someone's own values for what the source says."""
    from . import covers

    with changing(item, by=by):
        for path in set(paths) & set(item.edited) & {*item.synced, "cover"}:
            if path == "cover":
                covers.show_the_sources(item)
            else:
                write(item, path, item.synced[path])
            item.edited = [kept for kept in item.edited if kept != path]
