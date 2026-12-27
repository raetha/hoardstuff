import json
from decimal import Decimal

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.lookup.doubt import clean, refuse
from hoardstuff.plugins import BadFile, Plugin, Read, Record, Result, Status, day

NEWEST = 1  # the format_version this reads: see exporting/gather.py
MOST = 100 * 1024 * 1024


class HoardStuff(Plugin):
    key, name = "hoardstuff", "HoardStuff"
    kinds = (
        "books", "screen", "music", "boardgames", "videogames", "lego", "cards", "sportscards", "coins", "stamps",
        "art", "jewelry", "barcode", "none",
    )  # fmt: skip
    about = gettext_lazy(
        "An export from this server or another one. Everything in it comes back, with the pictures and files "
        "when it is the zip file."
    )
    file_help = gettext_lazy("There: open the account page, then Export your collections. Choose JSON.")

    def recognises(self, file):
        return b'"hoardstuff-export"' in self._json(file)[:20_000]

    def read_file(self, file):
        try:
            document = clean(json.loads(self._json(file), parse_constant=refuse))
        except (ValueError, RecursionError) as exc:
            raise BadFile(_("This export is damaged. Try exporting it again.")) from exc
        if document["format_version"] > NEWEST:
            raise BadFile(_("This export is from a newer HoardStuff. Update this one first."))
        currency = document.get("currency", "")
        found = Result(self.key)
        for shelf in document["collections"]:
            for number, thing in enumerate(shelf["items"], 1):
                found.records.append(record_of(thing, shelf["name"], number, currency, file))
        return found

    @staticmethod
    def _json(file) -> bytes:
        if not file.is_zip:
            return file.content if file.content.lstrip()[:1] == b"{" else b""
        name = next((name for name in file.names if name.startswith("hoardstuff-") and name.endswith(".json")), "")
        return file.inside(name, MOST) if name else b""


def record_of(thing: dict, group: str, line: int, currency: str, file) -> Record:
    yours, source = thing.get("yours", {}), thing.get("source", {})
    gone = thing.get("gone", {})
    kind, _mark, number = source.get("id", "").partition("/")
    cover = next((picture["file"] for picture in thing.get("pictures", []) if {"cover", "file"} <= set(picture)), "")
    spine = thing.get("spine", {}).get("file", "")
    return Record(
        title=thing["title"], line=line, maker=thing.get("maker", ""), year=thing.get("year"),
        key=str(thing.get("id", "")), box=str(thing.get("box", {}).get("id", "")),
        identifier=thing.get("identifier", ""), amazon=thing.get("amazon", ""), series=thing.get("series", ""),
        series_number=thing.get("series_number", ""), data=thing.get("details", {}),
        group=group, owned="how" not in gone, copies=thing.get("copies", 1), condition=thing.get("condition", ""),
        signed=thing.get("signed", False), signed_by=thing.get("signed_by", ""),
        location=" > ".join(thing.get("place", [])), acquired_on=day(thing.get("acquired_on", "")),
        store=thing.get("store", ""), currency=currency, notes=thing.get("notes", ""),
        price=Decimal(str(thing["price"])) if "price" in thing else None,
        gone=gone.get("how", ""), gone_on=day(gone.get("on", "")), gone_to=gone.get("to", ""),
        gone_for=Decimal(str(gone["got"])) if "got" in gone else None,
        value=Decimal(str(thing["value"])) if "value" in thing else None, valued_on=day(thing.get("valued_on", "")),
        status=Status(yours["status"]) if "status" in yours else None,
        reads=[Read(day(read.get("started", "")), day(read.get("finished", ""))) for read in yours.get("reads", [])],
        read_count=yours.get("times", 0), pages_read=yours.get("pages_read"), seconds_heard=yours.get("seconds_heard"),
        rating=Decimal(str(yours["rating"])) if "rating" in yours else None, review=yours.get("review", ""),
        tags=yours.get("lists", []),
        cover=file.inside(cover) if cover else b"",
        spine=file.inside(spine) if spine else b"",
        ids={"tmdb": number} if source.get("key") == "tmdb" and kind == "movie" and number else {},
        # Not its number there: another server's thing can have the same one.
    )  # fmt: skip
