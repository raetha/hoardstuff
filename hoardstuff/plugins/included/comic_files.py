import posixpath
import re
from xml.etree import ElementTree

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import (
    BadFile,
    Plugin,
    Record,
    Result,
    comic_format,
    comic_title,
    filled,
    identifier,
    language,
    listed,
    plain,
    series_name,
    whole,
    year,
)  # fmt: skip

ABOUT = "comicinfo.xml"
PICTURES = (".jpg", ".jpeg", ".png", ".webp")


class ComicFiles(Plugin):
    """Reads ComicInfo.xml, which most programs for digital comics put in a CBZ file, and the first page."""

    key, name, kinds = "comicinfo", "Comic files (CBZ)", ("comics",)
    about = gettext_lazy(
        "Digital comics you have as files. Only the details and the cover are kept, not the comic itself."
    )
    file_help = gettext_lazy(
        "Pick one or more .cbz files. They need details inside, as ComicTagger, Kavita and Mylar write them."
    )

    def recognises(self, file):
        return any(_is_about(name) for name in file.names)

    def read_file(self, file):
        try:
            about = ElementTree.fromstring(file.inside(next(name for name in file.names if _is_about(name))))
        except (ElementTree.ParseError, LookupError, ValueError) as exc:
            raise BadFile(_("The details in this comic are damaged.")) from exc
        record = record_of(about)
        if not record.title:
            return Result(self.key, skipped=[1])
        record.cover = _cover(file, about)
        return Result(self.key, [record])


def _is_about(name: str) -> bool:
    return posixpath.basename(name).lower() == ABOUT


def record_of(about) -> Record:
    def said(tag: str) -> str:
        return " ".join((about.findtext(tag) or "").split())

    def number(tag: str) -> int | None:
        found = whole(said(tag))  # -1 is for not known
        return found or None

    series, issue, title = said("Series"), said("Number"), said("Title")
    # Some count the runs of a series and others write the year it started.
    began = year(said("Volume"))
    collected = comic_format(said("Format")) in ("Paperback", "Hardcover")
    name = comic_title(series, issue, comic_format(said("Format")) if collected else "", title)
    published = [number(tag) for tag in ("Year", "Month", "Day")]
    known = published[: next((at for at, part in enumerate(published) if not part), 3)]
    return Record(
        title=name if series else title,
        line=1,
        maker=", ".join(listed(said("Writer"))),
        year=published[0],
        identifier=identifier(said("GTIN")) or "",
        series=series_name(series, began) if series else "",
        series_number=issue if series else "",
        data=filled(
            format="Digital",
            file="CBZ",
            artists=listed(said("Penciller")),
            publisher=said("Publisher"),
            published="-".join(f"{part:02}" for part in known),
            pages=number("PageCount"),
            arcs=listed(said("StoryArc")),
            characters=listed(said("Characters")),
            genre=listed(said("Genre")),
            age_rating="" if said("AgeRating") == "Unknown" else said("AgeRating"),
            language=language(said("LanguageISO").partition("-")[0]),
            summary=plain(about.findtext("Summary") or ""),
        ),
        group="Comic files",
        owned=True,
    )


def _cover(file, about) -> bytes:
    pages = [name for name in file.names if name.lower().endswith(PICTURES) and "__MACOSX" not in name]
    pages.sort(key=lambda name: [int(part) if part.isdecimal() else part for part in re.split(r"(\d+)", name.lower())])
    marked = next((page.get("Image", "") for page in about.iter("Page") if page.get("Type") == "FrontCover"), "")
    at = int(marked) if marked.isdecimal() and int(marked) < len(pages) else 0
    try:
        return file.inside(pages[at]) if pages else b""
    except BadFile:
        return b""  # the details are still worth having
