import csv
import gzip
import io
from functools import lru_cache
from urllib.parse import quote

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import PAGE, Candidate, Plugin, SourceError, Words, fetch, terms, whole

MOST = 60 * 1024 * 1024  # unpacked


@lru_cache(maxsize=4)
def _rows(packed: bytes) -> list[dict]:
    try:
        with gzip.open(io.BytesIO(packed)) as file:
            text = file.read(MOST + 1)
    except (OSError, EOFError) as exc:
        raise SourceError(_("Rebrickable sent something that can't be read.")) from exc
    if len(text) > MOST:
        raise SourceError(_("Rebrickable sent more than expected."))
    return list(csv.DictReader(io.StringIO(text.decode("utf-8-sig"))))


class Rebrickable(Plugin):
    """LEGO sets from the lists that Rebrickable makes every day for anyone to use. They need no key, and what
    people look for never leaves the server."""

    key, name, kinds = "rebrickable", "Rebrickable", ("lego",)
    about = gettext_lazy("LEGO sets by name or number, with pictures and pieces.")
    rank = 20

    @classmethod
    def _list(cls, name: str) -> list[dict]:
        packed = fetch(cls.name, f"https://cdn.rebrickable.com/media/downloads/{name}.csv.gz")
        return _rows(packed) if packed else []

    @classmethod
    def _themes(cls) -> dict[str, list[str]]:
        """Each theme's name with those above it, the widest first."""
        known, found = {row["id"]: row for row in cls._list("themes")}, {}
        for number, row in known.items():
            names = []
            while row and len(names) < 6:
                names.insert(0, row["name"])
                row = known.get(row["parent_id"])
            found[number] = names
        return found

    @classmethod
    def search(cls, words: Words, kind: str = "", page: int = 1) -> list[Candidate]:
        wanted = [word.casefold() for word in terms(words.title or words.text) if word.casefold() != "lego"]
        number, theme = words.number.strip().casefold(), words.maker.strip().casefold()
        if not (wanted or number or theme or words.year):
            return []
        themes, found = cls._themes(), []
        for row in cls._list("sets"):
            names, code = themes.get(row["theme_id"], []), row["set_num"].casefold()
            text = f"{code} {row['name']} {' '.join(names)}".casefold()
            if number and number not in (code, code.partition("-")[0]):
                continue
            if words.year and row["year"] != str(words.year) or theme not in " ".join(names).casefold():
                continue
            if all(word in text for word in wanted):
                exact = code.partition("-")[0] in wanted or code in wanted
                in_name = all(word in row["name"].casefold() for word in wanted)
                # What has no pieces is a book, a key ring or a bundle.
                found.append(((not exact, row["num_parts"] == "0", not in_name, -int(row["year"] or 0)), row))
        found.sort(key=lambda pair: pair[0])
        return [cls._set(row, themes) for _, row in found[(page - 1) * PAGE : page * PAGE]]

    @classmethod
    def by_id(cls, source_id: str, kind: str) -> Candidate | None:
        row = next((row for row in cls._list("sets") if row["set_num"] == source_id), None)
        return cls._set(row, cls._themes()) if row else None

    @classmethod
    def enrich(cls, found: Candidate) -> Candidate:
        """Counts the minifigures, which are in lists of their own."""
        versions = [row for row in cls._list("inventories") if row["set_num"] == found.source_id]
        if versions:
            newest = max(versions, key=lambda row: int(row["version"]))["id"]
            figures = [row for row in cls._list("inventory_minifigs") if row["inventory_id"] == newest]
            found.data["minifigs"] = sum(int(row["quantity"]) for row in figures) or None
        return found

    @classmethod
    def _set(cls, row: dict, themes: dict) -> Candidate:
        names, picture = themes.get(row["theme_id"], []), row.get("img_url") or ""
        return Candidate(
            title=row["name"],
            maker=names[0] if names else "",
            year=whole(row["year"]),
            data={
                "release": row["set_num"],  # only shown among the results
                "set_number": row["set_num"],
                "pieces": whole(row["num_parts"]) or None,
                "subtheme": " > ".join(names[1:]),
            },
            cover_url=picture if picture.startswith("https://") else "",
            source=cls.key,
            source_id=row["set_num"],
            source_url=f"https://rebrickable.com/sets/{quote(row['set_num'])}/",
        )
