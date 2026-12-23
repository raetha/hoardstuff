import io
import zipfile

import pytest

from hoardstuff.importing import read
from hoardstuff.plugins import BadFile, File

CONTAINER = """<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>
<rootfile full-path="OEBPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""
EPUB_2 = """<package xmlns="http://www.idpf.org/2007/opf" version="2.0">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
<dc:title>Mort</dc:title><dc:creator opf:role="aut">Terry  Pratchett</dc:creator>
<dc:creator opf:role="ill">Josh Kirby</dc:creator><dc:date>1987-11-12</dc:date><dc:publisher>Gollancz</dc:publisher>
<dc:identifier>urn:uuid:1234</dc:identifier><dc:identifier opf:scheme="ISBN">urn:isbn:9780441013593</dc:identifier>
<dc:subject>Fantasy</dc:subject><dc:subject>Humour</dc:subject><dc:description>&lt;p&gt;Death.&lt;/p&gt;</dc:description>
<meta name="calibre:series" content="Discworld"/><meta name="calibre:series_index" content="4.0"/>
<meta name="cover" content="pic"/></metadata>
<manifest><item id="pic" href="images/my%20cover.jpg" media-type="image/jpeg"/></manifest></package>"""
EPUB_3 = """<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:title>Mort</dc:title><dc:creator id="a">Terry Pratchett</dc:creator><dc:creator id="b">Someone Else</dc:creator>
<meta refines="#a" property="role">aut</meta><meta refines="#b" property="role">edt</meta>
<meta id="s" property="belongs-to-collection">Discworld</meta><meta refines="#s" property="group-position">4</meta>
<meta refines="#s" property="collection-type">series</meta></metadata>
<manifest><item id="x" href="../cover.png" media-type="image/png" properties="cover-image"/></manifest></package>"""


def epub(package, **more):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as book:
        book.writestr("mimetype", "application/epub+zip")
        book.writestr("META-INF/container.xml", CONTAINER)
        book.writestr("OEBPS/book.opf", package)
        for name, content in more.items():
            book.writestr(name, content)
    return out.getvalue()


def test_epub_2():
    result = read(epub(EPUB_2, **{"OEBPS/images/my cover.jpg": b"picture"}), "books")
    [mort] = result.records
    assert (result.source, mort.title, mort.maker, mort.year) == ("epub", "Mort", "Terry Pratchett", 1987)
    assert (mort.series, mort.series_number, mort.identifier) == ("Discworld", "4", "9780441013593")
    assert mort.data == {
        "format": "Ebook", "file": "EPUB", "publisher": "Gollancz", "subjects": ["Fantasy", "Humour"],
        "summary": "Death.",
    }  # fmt: skip
    assert (mort.cover, mort.source_id, mort.owned) == (b"picture", "urn:uuid:1234", True)


def test_epub_3():
    [mort] = read(epub(EPUB_3, **{"cover.png": b"picture"}), "books").records
    assert (mort.maker, mort.series, mort.series_number, mort.cover) == (
        "Terry Pratchett",
        "Discworld",
        "4",
        b"picture",
    )


def test_epub_without_much():
    [mort] = read(epub(EPUB_2), "books").records  # its cover isn't in the file
    assert mort.cover == b""
    assert read(epub(EPUB_2.replace("Mort", "")), "books").skipped == [1]
    for package in ("<package", "<package/>"):
        with pytest.raises(BadFile):
            read(epub(package), "books")


def test_other_zip_files():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as other:
        other.writestr("big", b"0" * 1_000_000)
    for content in (out.getvalue(), b"PK\x03\x04 broken"):
        with pytest.raises(BadFile):
            read(content, "books")
    with pytest.raises(BadFile, match="too big"):
        File(out.getvalue()).inside("big", most=1000)
