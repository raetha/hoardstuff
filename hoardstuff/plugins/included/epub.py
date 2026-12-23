import posixpath
from urllib.parse import unquote
from xml.etree import ElementTree

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.plugins import BadFile, Plugin, Record, Result, filled, identifier, plain, year

CONTAINER = "META-INF/container.xml"
NAMES = {
    "c": "urn:oasis:names:tc:opendocument:xmlns:container",
    "dc": "http://purl.org/dc/elements/1.1/",
    "opf": "http://www.idpf.org/2007/opf",
}
ROLE = f"{{{NAMES['opf']}}}role"


class Epub(Plugin):
    """Reads what a publisher wrote about the book, and nothing of its text. Locked books have it in the open."""

    key, name, kinds = "epub", "EPUB files", ("books",)
    about = gettext_lazy("Ebooks you have as files. Only the details and the cover are kept, not the book itself.")
    file_help = gettext_lazy("Pick one or more .epub files.")

    def recognises(self, file):
        return CONTAINER in file.names

    def read_file(self, file):
        found = _xml(file.inside(CONTAINER)).find(".//c:rootfile", NAMES)
        path = found.get("full-path", "") if found is not None else ""
        package = _xml(file.inside(path))
        about = package.find("opf:metadata", NAMES)
        if about is None:
            raise BadFile(_("This ebook doesn't say what it is."))
        record = record_of(about)
        if not record.title:
            return Result(self.key, skipped=[1])
        record.cover = _cover(file, package, posixpath.dirname(path))
        return Result(self.key, [record])


def record_of(about) -> Record:
    def texts(tag: str) -> list[str]:
        return [" ".join(found.text.split()) for found in about.findall(f"dc:{tag}", NAMES) if found.text]

    # EPUB 3 says more about an element in others that point at it. EPUB 2 has attributes, and calibre its own names.
    more, named = {}, {}
    for meta in about.findall("opf:meta", NAMES):
        if about_id := meta.get("refines", "").removeprefix("#"):
            more.setdefault(about_id, {})[meta.get("property")] = (meta.text or "").strip()
        elif meta.get("name"):
            named[meta.get("name")] = meta.get("content", "")
    series = named.get("calibre:series", ""), named.get("calibre:series_index", "").removesuffix(".0")
    for meta in about.findall("opf:meta[@property='belongs-to-collection']", NAMES):
        refined = more.get(meta.get("id"), {})
        if refined.get("collection-type", "series") == "series" and not series[0]:
            series = (meta.text or "").strip(), refined.get("group-position", "")
    writers = [
        " ".join(maker.text.split())
        for maker in about.findall("dc:creator", NAMES)
        if maker.text and (maker.get(ROLE) or more.get(maker.get("id"), {}).get("role") or "aut") == "aut"
    ]
    numbers = [text.lower().removeprefix("urn:").removeprefix("isbn:") for text in texts("identifier")]
    isbn = next((code for text in numbers if (code := identifier(text)) and code.startswith(("978", "979"))), "")
    titles, dates, summaries = texts("title"), texts("date"), texts("description")
    return Record(
        title=titles[0] if titles else "",
        line=1,
        maker=", ".join(dict.fromkeys(writers)),
        year=year(dates[0]) if dates else None,
        identifier=isbn,
        series=series[0],
        series_number=series[1] if series[0] else "",
        data=filled(
            format="Ebook",
            file="EPUB",
            publisher=next(iter(texts("publisher")), ""),
            subjects=texts("subject"),
            summary=plain(summaries[0]) if summaries else "",
        ),
        group="Ebook files",
        owned=True,
        source_id=next(iter(texts("identifier")), ""),
    )


def _cover(file, package, folder: str) -> bytes:
    items = {item.get("id"): item for item in package.findall("opf:manifest/opf:item", NAMES)}
    old = package.find("opf:metadata/opf:meta[@name='cover']", NAMES)
    marked = [item for item in items.values() if "cover-image" in item.get("properties", "").split()]
    item = marked[0] if marked else items.get(old.get("content")) if old is not None else None
    if item is None or not item.get("media-type", "").startswith("image/"):
        return b""
    try:
        return file.inside(posixpath.normpath(posixpath.join(folder, unquote(item.get("href", "")))))
    except BadFile:
        return b""  # the details are still worth having


def _xml(content: bytes):
    try:
        return ElementTree.fromstring(content)
    except (ElementTree.ParseError, LookupError, ValueError) as exc:
        raise BadFile(_("This ebook is damaged.")) from exc
