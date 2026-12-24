"""The files here are made up. Their headings follow what each tracker exports, cut down to a few rows."""

import io
import json
import zipfile
from datetime import date
from decimal import Decimal

import pytest

from hoardstuff.importing import read
from hoardstuff.plugins import BadFile, Read, Status

GOODREADS = """\
Book Id,Title,Author,Author l-f,Additional Authors,ISBN,ISBN13,My Rating,Average Rating,Publisher,Binding,\
Number of Pages,Year Published,Original Publication Year,Date Read,Date Added,Bookshelves,\
Bookshelves with positions,Exclusive Shelf,My Review,Spoiler,Private Notes,Read Count,Owned Copies
44767458,"Dune (Dune, #1)",Frank  Herbert,"Herbert, Frank",,="0441013597",="9780441013593",5,4.27,Ace,Hardcover,\
658,2019,1965,2024/03/09,2023/12/25,"sci-fi, favourites","sci-fi (#4), favourites (#2)",read,\
"Sand.<br/><br/>I <3 it &amp; more.",,Lent to Sam,2,1
1,Good Omens,Terry Pratchett,"Pratchett, Terry",Neil Gaiman,="",="",0,4.25,,Kindle Edition,,2011,1990,,\
2024/01/02,currently-reading,currently-reading (#1),currently-reading,,,,1,0
2,The Hobbit,J.R.R. Tolkien,"Tolkien, J.R.R.",,="",="",0,4.29,,Paperback,366,2002,1937,,2024/01/02,to-read,\
to-read (#1),to-read,,,,0,0
"""


def test_goodreads():
    result = read(GOODREADS.encode(), "books")
    assert result.source == "goodreads"
    assert result.groups == {"read": 1, "currently-reading": 1, "to-read": 1}
    dune, omens, hobbit = result.records
    assert (dune.title, dune.series, dune.series_number) == ("Dune", "Dune", "1")
    assert (dune.maker, dune.year, dune.identifier) == ("Frank Herbert", 1965, "9780441013593")
    assert dune.data == {"format": "Hardcover", "publisher": "Ace", "published": "2019", "pages": 658}
    assert dune.tags == ["sci-fi", "favourites"]
    assert (dune.rating, dune.review) == (Decimal(5), "Sand.\n\nI <3 it & more.")
    assert (dune.status, dune.reads, dune.read_count) == (Status.READ, [Read(finished=date(2024, 3, 9))], 2)
    assert (dune.owned, dune.notes, dune.source_id) == (True, "Lent to Sam", "44767458")
    assert (omens.maker, omens.status, omens.tags) == ("Terry Pratchett, Neil Gaiman", Status.READING, [])
    assert (omens.data["format"], omens.identifier, omens.rating) == ("Ebook", "", None)
    assert (hobbit.status, hobbit.owned, hobbit.copies) == (Status.WANTED, None, 1)
    assert omens.read_count == 0  # Goodreads counts the time that someone is still in


def test_goodreads_oddities():
    head = "Book Id,Title,Author,My Rating,Binding,Number of Pages,Year Published,Original Publication Year,"
    rows = """\
1,The Iliad,Homer,4.0,Paperback,0,2020,-750,read
2,Robin Hood #3,Someone,0,Kindle Edition,24,2016,,to-read
3,"Robin Hood, Vol. 2: The Forest (Robin Hood, #2)",Someone,0,Paperback,120,2006,1993,to-read
4,Beowulf,Unknown,0,Paperback,,1999,975,to-read
"""
    iliad, issue, volume, beowulf = read(f"{head}Exclusive Shelf\n{rows}".encode(), "books").records
    assert (iliad.year, iliad.rating, iliad.kind) == (None, Decimal(4), "books")  # not the year of the paperback
    assert "pages" not in iliad.data and iliad.data["published"] == "2020"
    assert (issue.kind, issue.series, issue.series_number, issue.year) == ("comics", "Robin Hood", "3", 2016)
    assert (volume.kind, volume.series, volume.series_number) == ("", "Robin Hood", "2")
    assert beowulf.year == 975


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Mort (Discworld, #4; Death, #1)", ("Mort", "Discworld", "4")),
        ("The Hobbit (Illustrated)", ("The Hobbit (Illustrated)", "", "")),
        ("Lord of the Rings (Middle Earth #2-4)", ("Lord of the Rings", "Middle Earth", "2-4")),
    ],
)
def test_goodreads_series(title, expected):
    from hoardstuff.plugins.included.goodreads import split_series

    assert split_series(title) == expected


def test_goodreads_personal_data():
    """The other file Goodreads gives people, which says too little about each book."""
    shelvings = json.dumps(
        [{"explanation": ["Your shelving of books."]}, {"read_status": "read", "book": "Dune (Dune, #1)"}], indent=2
    ).encode()
    inner, whole = io.BytesIO(), io.BytesIO()
    with zipfile.ZipFile(inner, "w") as packed:
        packed.writestr("shelvings.json", shelvings)
    with zipfile.ZipFile(whole, "w") as packed:
        packed.writestr("README", "About your data")
        packed.writestr("shelvings.zip", inner.getvalue())
    for content in (shelvings, inner.getvalue(), whole.getvalue()):
        with pytest.raises(BadFile, match="Export Library"):
            read(content, "books")


def test_storygraph():
    content = """\
Title,Authors,Contributors,ISBN/UID,Format,Read Status,Date Added,Last Date Read,Dates Read,Read Count,Star Rating,\
Review,Tags,Owned?
Dune,Frank Herbert,,9780441013593,audio,read,2023/01/01,2024/03/09,"2024/03/01-2024/03/09, 2020/05/05",2,4.25,,,Yes
Zine,Someone,,3f0c-11aa,digital,did-not-finish,2023/01/01,,,0,,,,No
"""
    dune, zine = read(content.encode(), "books").records
    assert dune.reads == [Read(date(2024, 3, 1), date(2024, 3, 9)), Read(None, date(2020, 5, 5))]
    assert (dune.rating, dune.data, dune.owned) == (Decimal("4.25"), {"format": "Audiobook"}, True)
    assert (zine.identifier, zine.source_id, zine.status) == ("", "3f0c-11aa", Status.STOPPED)


def test_discogs():
    content = """\
Catalog#,Artist,Title,Label,Format,Rating,Released,release_id,CollectionFolder,Date Added,\
Collection Media Condition,Collection Sleeve Condition,Collection Notes
TPLP71,Björk,Homogenic,One Little Indian,"2xLP, Album, RE",4,2010,2345,Living room,2024-01-02 10:11:12,\
Near Mint (NM or M-),Very Good Plus (VG+),From Sam
SUB1,Nirvana (2),Local,Self,"7"", Single",,0,77,Uncategorized,2024-01-02 10:11:12,,,
"""
    homogenic, local = read(content.encode(), "music").records
    assert homogenic.data == {"format": "LP", "label": "One Little Indian", "catalogue_number": "TPLP71", "discs": 2}
    assert (homogenic.condition, homogenic.group, homogenic.rating) == ("fine", "Living room", Decimal(4))
    assert homogenic.notes == "From Sam\nSleeve: Very Good Plus (VG+)"
    assert (local.maker, local.data["format"], local.year) == ("Nirvana", '7" single', None)


@pytest.mark.parametrize(
    ("grade", "expected"),
    [("Mint (M)", "new"), ("Very Good (VG)", "good"), ("Good (G)", "worn"), ("Poor (P)", "damaged"), ("", "")],
)
def test_discogs_grades(grade, expected):
    content = f"Artist,Title,release_id,Collection Media Condition\nA,B,1,{grade}\n"
    assert read(content.encode(), "music").records[0].condition == expected


def test_boardgamegeek():
    content = """\
objectname,objectid,rating,own,wishlist,prevowned,avgweight,yearpublished,minplayers,maxplayers,playingtime,\
itemtype,pricepaid,pp_currency,acquisitiondate,acquiredfrom,quantity,privatecomment,\
version_publishers,version_nickname,version_yearpublished
Azul  – Mini,230802,8.5,1,0,0,1.77,2017,2,4,45,standalone,34.99,USD,2024-02-03,Local shop,1,Sleeved,\
Next Move,English deluxe edition,0
Root,237182,N/A,0,1,0,3.8,2018,2,4,90,standalone,,,,,,
"""
    result = read(content.encode(), "boardgames")
    azul, root = result.records
    assert azul.data == {
        "format": "Base game", "min_players": 2, "max_players": 4, "minutes": 45, "complexity": "1.8",
        "edition": "English deluxe edition", "publisher": "Next Move",
    }  # fmt: skip
    assert (azul.title, azul.year) == ("Azul – Mini", 2017)
    assert (azul.price, azul.currency, azul.acquired_on) == (Decimal("34.99"), "USD", date(2024, 2, 3))
    assert (azul.store, azul.notes, azul.rating) == ("Local shop", "Sleeved", Decimal("4.25"))
    assert (root.group, root.owned, root.rating) == ("Wish list", False, None)


DVD_PROFILER = """<?xml version="1.0" encoding="windows-1252"?>
<Collection><DVD><ID>043396540507.4</ID><MediaTypes><DVD>True</DVD><HDDVD>False</HDDVD><BluRay>True</BluRay></MediaTypes>
<UPC>0-43396-54050-3</UPC><CollectionType>Owned</CollectionType><Title>Am\xe9lie</Title>
<ProductionYear>2001</ProductionYear><RunningTime>122</RunningTime><Rating>R</Rating>
<Genres><Genre>Comedy</Genre><Genre>Romance</Genre><Genre /></Genres><Regions><Region>1</Region></Regions>
<Studios><Studio>UGC</Studio></Studios>
<Actors><Divider Caption="Cast" /><Actor FirstName="Audrey" MiddleName="" LastName="Tautou" Role="Am\xe9lie" /></Actors>
<Credits><Credit FirstName="Jean-Pierre" MiddleName="" LastName="Jeunet" CreditType="Direction"
CreditSubtype="Director" />
<Credit FirstName="Guillaume" MiddleName="" LastName="Laurant" CreditType="Writing"
CreditSubtype="Screenwriter" /></Credits>
<Discs><Disc /><Disc /></Discs><Overview>Sweet.</Overview><Review Film="8" Video="0" />
<PurchaseInfo><PurchasePrice DenominationType="USD" FormattedValue="$9.99">9.99</PurchasePrice>
<PurchasePlace>Best Buy</PurchasePlace><PurchaseDate>2009-04-13</PurchaseDate></PurchaseInfo></DVD>
<DVD><Title>Later</Title><CollectionType>Wish List</CollectionType></DVD><DVD><Title /></DVD></Collection>"""


def test_dvd_profiler():
    result = read(DVD_PROFILER.encode("cp1252"), "screen")
    amelie, later = result.records
    assert (result.source, result.skipped) == ("dvd-profiler", [3])
    assert (amelie.title, amelie.maker, amelie.year) == ("Amélie", "Jean-Pierre Jeunet", 2001)
    assert amelie.data == {
        "format": "Blu-ray", "runtime": 122, "cast": ["Audrey Tautou"], "genre": ["Comedy", "Romance"], "studio": "UGC",
        "certificate": "R", "region": "1", "discs": 2, "summary": "Sweet.",
    }  # fmt: skip
    assert (amelie.price, amelie.currency, amelie.store) == (Decimal("9.99"), "USD", "Best Buy")
    assert (amelie.acquired_on, amelie.rating, amelie.owned) == (date(2009, 4, 13), Decimal(4), True)
    assert (later.group, later.owned, later.price) == ("Wish List", False, None)

    one = DVD_PROFILER.partition("<Collection>")[2].partition("<DVD><Title>")[0]
    assert [record.title for record in read(one.encode(), "screen").records] == ["Amélie"]


def test_xml_that_grows_or_is_something_else_is_refused():
    lol = "".join(f'<!ENTITY l{n} "{f"&l{n - 1};" * 10}">' for n in range(1, 10))
    bomb = f'<!DOCTYPE c [<!ENTITY l0 "{"x" * 100}">{lol}]><Collection><DVD><Title>&l9;</Title></DVD></Collection>'
    for content in (bomb, "<html><p>Sign in</p></html>", "<Collection><DVD>", "<Collection></Collection>"):
        with pytest.raises(BadFile):
            read(content.encode(), "screen")


def test_any_spreadsheet():
    content = (
        "Author;Title;ISBN;Page Count;Purchase Price;Purchase Date;My Rating;Shoe size\n"
        "Frank Herbert;Dune;0-441-01359-7;658;12,50 €;25/12/2023;9;44\n;;;1;;;;\n"
    )
    result = read(content.encode("cp1252"), "books")
    dune = result.records[0]
    assert (dune.title, dune.maker, dune.identifier) == ("Dune", "Frank Herbert", "9780441013593")
    assert (dune.data, dune.price, dune.acquired_on) == ({"pages": 658}, Decimal("12.50"), date(2023, 12, 25))
    assert dune.rating == Decimal("4.5")
    assert (result.unused, result.skipped) == (["Shoe size"], [3])

    chosen = read(content.encode("cp1252"), "books", {"Title": "title", "Shoe size": "notes", "ISBN": "nonsense"})
    assert (chosen.records[0].notes, chosen.records[0].identifier) == ("44", "")


def test_a_date_that_could_be_two_days_is_left_out():
    content = "Title,Purchase Date\nDune,03/04/2023\n"
    assert read(content.encode(), "books").records[0].acquired_on is None


@pytest.mark.parametrize("content", [b"", b"Title,Author\n", b"\x89PNG\0\0\0", b"Colour,Size\nred,4\n"])
def test_files_that_hold_no_list(content):
    with pytest.raises(BadFile):
        read(content, "books")


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "cp1252"])
def test_encodings(encoding):
    assert read("Title\tAuthor\nÉté\tZoë\n".encode(encoding), "books").records[0].title == "Été"


@pytest.mark.parametrize(
    ("written", "expected"),
    [("$1,234.50", "1234.50"), ("1.234,50 €", "1234.50"), ("1,234", "1234"), ("7", "7"), ("free", None)],
)
def test_prices(written, expected):
    content = f'Title,Price\nDune,"{written}"\n'
    assert read(content.encode(), "books").records[0].price == (Decimal(expected) if expected else None)
