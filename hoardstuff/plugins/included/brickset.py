import json
import re

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import (
    PAGE,
    Candidate,
    LookupKey,
    Plugin,
    SourceError,
    Words,
    fetch,
    identifier,
    read_json,
    terms,
)


class Brickset(Plugin):
    """LEGO sets, for whoever has a key. It allows 100 questions a day."""

    key, name, kinds = "brickset", "Brickset", ("lego",)
    about = gettext_lazy("LEGO sets, with barcodes, minifigures and ages.")
    rank = 10
    lookup_key = LookupKey(
        gettext_lazy("Barcodes, minifigures and ages for LEGO sets."),
        "https://raetha.github.io/hoardstuff/guide/keys.html#brickset",
    )

    @classmethod
    def _sets(cls, **asked) -> list[Candidate]:
        params = {"apiKey": cls.lookup_login()[1], "userHash": "", "params": json.dumps(asked)}
        answer = read_json(cls.name, fetch(cls.name, "https://brickset.com/api/v3.asmx/getSets", params))
        if answer.get("status") == "error":
            raise SourceError(_("Brickset says: %(error)s.") % {"error": str(answer.get("message") or "error")[:100]})
        return [cls._set(found) for found in answer.get("sets") or [] if found.get("name")]

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        text = " ".join(word for word in terms(words.title or words.text) if word.casefold() != "lego")
        number = words.number.strip()
        if re.fullmatch(r"\w+-\d+", number):
            return cls._sets(setNumber=number)
        asked = {"query": number or text, "theme": words.maker, "year": str(words.year or "")}
        asked = {name: value for name, value in asked.items() if value}
        if not asked:
            return []
        found = cls._sets(**asked, pageSize=PAGE, pageNumber=page)
        # It looks for the number in names too.
        wanted = number or text
        return sorted(found, key=lambda one: one.source_id.partition("-")[0] != wanted)

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        if not cls.ready():
            raise SourceError(_("%(name)s needs a key.") % {"name": cls.name})
        return next(iter(cls._sets(setNumber=source_id)), None)

    @classmethod
    def _set(cls, found: dict) -> Candidate:
        number = f"{found.get('number')}-{found.get('numberVariant') or 1}"
        codes, picture = found.get("barcode") or {}, found.get("image") or {}
        return Candidate(
            title=found["name"],
            maker=found.get("theme") or "",
            year=found.get("year"),
            identifier=next((code for name in ("EAN", "UPC") if (code := identifier(codes.get(name) or ""))), ""),
            data={
                "release": number,  # only shown among the results
                "set_number": number,
                "pieces": found.get("pieces"),
                "minifigs": found.get("minifigs"),
                "subtheme": found.get("subtheme") or "",
                "min_age": (found.get("ageRange") or {}).get("min"),
            },
            cover_url=picture.get("thumbnailURL") or picture.get("imageURL") or "",
            cover_full=picture.get("imageURL") or "",
            source=cls.key,
            source_id=number,
            source_url=found.get("bricksetURL") or "",
        )
