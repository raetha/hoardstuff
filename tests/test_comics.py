"""The answers here follow the source code of Metron and the Grand Comics Database, cut down to what is read."""

import io
import zipfile
from datetime import date
from decimal import Decimal

import pytest
import requests
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from hoardstuff import lookup
from hoardstuff.connections.models import Connection
from hoardstuff.importing.filling import fill
from hoardstuff.importing.spreadsheet import read_spreadsheet
from hoardstuff.inventory import identifiers
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lookup import Words
from hoardstuff.lookup.comics import Asked, read
from hoardstuff.plugins import File
from hoardstuff.plugins.comics import comic_format, comic_title
from hoardstuff.plugins.included.clz_comics import ClzComics
from hoardstuff.plugins.included.comic_files import ComicFiles
from hoardstuff.plugins.included.kindle import Kindle
from hoardstuff.plugins.included.metron import Metron
from hoardstuff.tracking import syncing
from hoardstuff.tracking.models import Link, OutsideId, Personal

from .conftest import Answer

UPC, VARIANT_UPC = "75960608936900111", "75960608936900121"
SERIES = {"id": 5, "name": "Ms. Marvel", "volume": 3, "year_began": 2014}
LISTED = {"id": 71, "series": SERIES, "number": "1", "issue": "Ms. Marvel (2014) #1", "cover_date": "2014-04-01",
          "store_date": None, "image": "https://static.metron.cloud/main.jpg"}  # fmt: skip
CLOSER = {
    **LISTED,
    "series": {**SERIES, "series_type": {"id": 13, "name": "Single Issue"}, "genres": [{"id": 1, "name": "Super-Hero"}],
               "language": "en"},
    "publisher": {"id": 1, "name": "Marvel"}, "title": "", "name": ["Meta Morphosis"], "isbn": "", "upc": UPC,
    "page": 32, "desc": "Kamala Khan gets powers.", "rating": {"id": 2, "name": "Teen"},
    "arcs": [{"id": 1, "name": "No Normal"}], "characters": [{"id": 1, "name": "Kamala Khan"}],
    "credits": [{"id": 1, "creator": "G. Willow Wilson", "role": [{"id": 1, "name": "Writer"}]},
                {"id": 2, "creator": "Adrian Alphona", "role": [{"id": 2, "name": "Artist"}]},
                {"id": 3, "creator": "Sara Pichelli", "role": [{"id": 3, "name": "Cover"}]}],
    "variants": [{"name": "Molina Variant", "price": None, "sku": "", "upc": VARIANT_UPC,
                  "image": "https://static.metron.cloud/variant.jpg"}],
    "resource_url": "https://metron.cloud/issue/ms-marvel-2014-1/",
}  # fmt: skip
GCD_SERIES = {
    "id": 9, "name": "Ms. Marvel", "year_began": 2014, "year_ended": 2015, "language": "en", "issue_count": 19,
    "publisher": {"id": 78, "name": "Marvel"}, "binding": "saddle-stitched", "publishing_format": "was ongoing series",
}  # fmt: skip
GCD_ISSUE = {
    "id": 1234, "series": {"id": 9, "name": "Ms. Marvel"}, "number": "1", "variant_name": "", "title": "",
    "publication_date": "April 2014", "key_date": "2014-04-00", "page_count": "36.000", "barcode": UPC, "isbn": "",
    "rating": "Rated T", "variant_of": None, "indicia_publisher": {"id": 1, "name": "Marvel Worldwide, Inc."},
}  # fmt: skip
GCD_STORIES = [
    {"type": {"id": 6, "name": "cover"}, "script": [], "pencils": ["Sara Pichelli"], "page_count": "1.000"},
    {"type": {"id": 19, "name": "comic story"}, "script": ["G. Willow Wilson (credited)"], "page_count": "20.000",
     "pencils": ["Adrian Alphona"], "genre": "superhero; teen", "synopsis": "Kamala sneaks out."},
]  # fmt: skip


@pytest.fixture
def comics(people):
    return Collection.objects.create(
        owner=people["robin"], name="Comics", type=CollectionType.objects.get(slug="comics")
    )


@pytest.fixture
def metron(db, web, monkeypatch):
    monkeypatch.setattr(Metron, "lookup_login", classmethod(lambda cls: ("", "tok")))
    web.answers["metron.cloud/api/issue/71/"] = CLOSER
    web.answers["metron.cloud/api/issue/"] = {"count": 1, "next": None, "results": [LISTED]}
    return web


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("759606089369 00111", UPC),
        ("0759606089369 00111", UPC),
        (UPC, UPC),
        ("759606089369", "759606089369"),
        ("9780441013593 51299", "9780441013593"),
        ("759606089368 00111", None),
        ("The 100", None),
    ],
)
def test_the_small_barcode_beside_a_comics_own(typed, kept):
    assert identifiers.parse(typed) == kept


@pytest.mark.parametrize(
    ("typed", "meant"),
    [
        ("Batman (2016) #12", [Asked("Batman", "12", 2016)]),
        ("Batman #12 (2016)", [Asked("Batman", "12", 2016)]),
        ("The Amazing Spider-Man 300", [Asked("The Amazing Spider-Man", "300"), Asked("The Amazing Spider-Man 300")]),
        ("Saga Vol. 2: The Will", [Asked("Saga", "2")]),
        ("Spider-Man 2099 #1", [Asked("Spider-Man 2099", "1")]),
        ("Saga", [Asked("Saga")]),
        (" ", []),
    ],
)
def test_reading_a_series_and_number(typed, meant):
    assert read(typed) == meant


def test_words_for_formats():
    said = {"Trade Paperback": "Paperback", "Omnibus": "Hardcover", "Digital Chapters": "Digital"}
    said |= {"One-Shot": "Single issue", "Limited Series": "Single issue", "": "", "Signed": ""}
    assert {text: comic_format(text) for text in said} == said
    assert comic_title("Saga", "2", "Paperback", "Volume two") == "Saga Vol. 2: Volume two"


def test_a_comic_by_its_full_barcode(metron):
    result = lookup.find("comics", "759606089369 00111")
    assert result.certain
    found = result.candidates[0]
    assert (found.title, found.maker, found.year, found.series, found.series_number, found.identifier) == (
        "Ms. Marvel #1", "G. Willow Wilson", 2014, "Ms. Marvel (2014)", "1", UPC,
    )  # fmt: skip
    assert found.data["artists"] == ["Adrian Alphona"] and found.data["format"] == "Single issue"
    assert found.data["language"] == "English" and found.data["edition"] == "" and not found.has_editions
    assert metron.asked[0][1]["Authorization"] == "Bearer tok"
    assert lookup.enrich(found) == found


def test_a_variant_keeps_its_own_cover(metron):
    found = lookup.find("comics", VARIANT_UPC).candidates[0]
    assert (found.data["edition"], found.source_id) == ("Molina Variant", f"71@{VARIANT_UPC}")
    assert found.cover_url.endswith("variant.jpg") and found.identifier == VARIANT_UPC
    again = lookup.again("metron", found.source_id, "comics")
    assert (again.source_id, again.cover_url) == (found.source_id, found.cover_url)
    assert lookup.again("metron", "71@gone", "comics") is None


def test_without_the_small_barcode_someone_picks(client, people, comics, web, monkeypatch):
    Connection.objects.create(service="metron", user=people["robin"], secret="tok")
    client.force_login(people["robin"])
    asked = []

    def ask(what, **params):
        asked.append(params)
        return {"results": [LISTED] if "upc_starts_with" in params else []}

    monkeypatch.setattr(Metron, "_ask", ask)
    page = client.get(reverse("item_find", args=[comics.pk]), {"q": UPC[:12]})
    assert "Add the small ones" in page.text and page.context["result"].candidates[0].title == "Ms. Marvel #1"
    assert not page.context["result"].certain and asked[1] == {"upc_starts_with": UPC[:12]}
    assert not any("upcitemdb" in address for address, _ in web.asked)


def test_searching_shows_the_covers_to_pick_from(client, people, comics, metron):
    client.force_login(people["robin"])
    url = reverse("item_find", args=[comics.pk])
    found = client.get(url, {"q": "ms marvel 1"}).context["result"].candidates[0]
    assert found.has_editions and found.title == "Ms. Marvel #1"
    page = client.get(url, {"editions": found.signed})
    assert "Covers of Ms. Marvel #1" in page.text
    main, variant = sorted(page.context["result"].candidates, key=lambda one: one.data["edition"])
    client.post(reverse("item_quick_add", args=[comics.pk]), {"candidate": variant.signed})
    client.post(reverse("item_quick_add", args=[comics.pk]), {"candidate": found.signed})
    one, other = comics.items.order_by("pk")
    assert (one.data["edition"], one.identifier) == ("Molina Variant", VARIANT_UPC)
    assert (other.maker, other.identifier) == ("G. Willow Wilson", UPC) and "covers" not in other.data
    assert "edition" not in other.data


def test_a_book_of_several_issues(metron):
    kind = {**CLOSER["series"], "series_type": {"id": 10, "name": "Trade Paperback"}}
    metron.answers["metron.cloud/api/issue/71/"] = {
        **CLOSER, "series": kind, "title": "No Normal", "upc": "", "isbn": "9780785190219",
    }  # fmt: skip
    found = lookup.again("metron", "71", "comics")
    assert (found.title, found.identifier) == ("Ms. Marvel Vol. 1: No Normal", "9780785190219")
    assert found.data["format"] == "Paperback"


def test_an_isbn_goes_to_open_library(metron):
    metron.answers["openlibrary.org/api/books"] = {
        "ISBN:9780785190219": {"title": "Ms. Marvel", "key": "/books/OL1M", "number_of_pages": 120}
    }
    found = lookup.find("comics", "9780785190219").candidates[0]
    assert found.source == "openlibrary" and not any("metron" in address for address, _ in metron.asked)


@pytest.fixture
def gcd(db, web):
    web.answers["comics.org/api/v2/series/9/"] = GCD_SERIES
    web.answers["comics.org/api/v2/series/"] = {"results": [
        {**GCD_SERIES, "id": 8, "name": "The Magnificent Ms. Marvel"}, GCD_SERIES,
    ]}  # fmt: skip
    web.answers["comics.org/api/v2/issues/1234/"] = {**GCD_ISSUE, "stories": GCD_STORIES}
    web.answers["comics.org/api/v2/issues/"] = {"results": [
        GCD_ISSUE, {**GCD_ISSUE, "id": 1235, "variant_name": "Molina Variant", "variant_of": 1234},
        {**GCD_ISSUE, "id": 99},
    ]}  # fmt: skip
    return web


def test_without_a_token_the_grand_comics_database_answers(gcd):
    found = lookup.find("comics", Words(title="Ms. Marvel #1", year=2014)).candidates[0]
    assert found.source == "gcd" and found.series == "Ms. Marvel (2014)" and found.has_editions
    assert [cover.source_id for cover in lookup.editions(found, Words("")).candidates] == ["1234", "1235"]
    closer = lookup.enrich(found)
    assert (closer.maker, closer.year, closer.identifier) == ("G. Willow Wilson", 2014, UPC)
    assert closer.data["artists"] == ["Adrian Alphona"] and closer.data["genre"] == ["Superhero", "Teen"]
    assert closer.data["publisher"] == "Marvel" and closer.data["pages"] == 36 and not closer.pictures


def test_the_grand_comics_database_by_barcode(gcd):
    gcd.answers["comics.org/api/v2/issues/"] = {"results": [GCD_ISSUE]}
    result = lookup.find("comics", UPC)
    assert result.certain and lookup.enrich(result.candidates[0]).series == "Ms. Marvel (2014)"


def test_a_comic_from_a_list_is_filled_in(people, comics, metron):
    item = Item.objects.create(
        collection=comics, title="Ms. Marvel #1", year=2014, series="Ms. Marvel (2014)", series_number="1"
    )
    fill(item)
    item.refresh_from_db()
    assert (item.source, item.maker) == ("metron", "G. Willow Wilson")


@pytest.mark.parametrize("series", ["Ms. Marvel (2014)", "Ms. Marvel", "Ms. Marvel (2016)"])
def test_a_digital_comic_from_a_list_without_a_year(people, comics, metron, series):
    item = Item.objects.create(
        collection=comics,
        title="Ms. Marvel #1",
        series=series,
        series_number="1",
        data={"format": "Digital"},
        edited=["data.format"],
    )
    if series != "Ms. Marvel (2014)":  # two runs with one name, and neither is surely this one
        other = {**LISTED, "id": 72, "series": {**SERIES, "year_began": 2006}}
        metron.answers["metron.cloud/api/issue/"] = {"count": 2, "next": None, "results": [LISTED, other]}
    fill(item)
    item.refresh_from_db()
    assert item.source == ("metron" if series == "Ms. Marvel (2014)" else "")
    assert (item.identifier, item.data["format"]) == ("", "Digital")


def test_series_and_number_in_their_own_boxes():
    assert read(Words(title="Saga", number="#12").as_comic)[0] == Asked("Saga", "12")
    assert read(Words("Saga 12").as_comic)[0] == Asked("Saga", "12")


# ---- files

CLZ = """Series,Issue,Variant Description,Publisher,Release Date,Format,Core ComicID,Full Title,Grade,Grading Company,\
Purchase Date,Purchase Price,Signed by,Slab Certification Number,Storage Box,Read,Read Date
Saga,1,,Image,"3/14/2012",Comic,501,Saga,9.8,CGC,12/25/2020,$40.00,Fiona Staples,123456,Box 1,Yes,1/20/2021
Ms. Marvel (2014),2,Second printing,Marvel,3/19/2014,Comic,502,,,,,,,,,No,
"""


def test_a_list_from_clz():
    file = File(CLZ.encode())
    assert ClzComics().recognises(file)
    saga, marvel = ClzComics().read_file(file).records
    assert (saga.title, saga.year, saga.price, saga.location) == ("Saga #1", 2012, Decimal("40.00"), "Box 1")
    assert saga.data["grade"] == "9.8" and saga.data["certificate_number"] == "123456" and saga.signed
    assert saga.acquired_on == date(2020, 12, 25) and saga.reads[0].finished == date(2021, 1, 20)
    assert (marvel.series, marvel.data["edition"], marvel.status) == ("Ms. Marvel (2014)", "Second printing", None)


def test_any_other_list_with_full_titles():
    file = File(b"Publisher Name,Series Name,Full Title,Release Date\nImage,Saga,Saga #1,2012-03-14\n")
    record = read_spreadsheet(file.table, "comics").records[0]
    assert (record.title, record.series, record.year) == ("Saga #1", "Saga", 2012)
    assert record.data["publisher"] == "Image"


# As the script writes it: https://responsive-muse.com/amazon-tools/export-kindle-library/
KINDLE = """\ufeff"Title","Author","Acquired as","Type","Read","ASIN","Store page","Read online"
"Batman (2016-) #50 (Batman (2016-))","King, Tom:Janin, Mikel:","Purchase","Comic","100%","B07D1","",""
"Hawkeye Vol. 1: My Life as a Weapon (Hawkeye)","Fraction, Matt & Aja, David","Purchase","Comic","40%","B00D2","",""
"Watchmen (2019 Edition)","Moore, Alan","Purchase","Comic","","B07W3","",""
"Saga #1","Vaughan, Brian K.","Kindle Unlimited","Comic","0%","B00E4","",""
"Piranesi","Clarke, Susanna","Purchase","Ebook","100%","B08P5","",""
"""


def test_comics_from_kindle():
    file = File(KINDLE.encode())
    assert Kindle().recognises(file)
    batman, hawkeye, watchmen, saga, piranesi = Kindle().read_file(file).records
    assert (batman.title, batman.series, batman.series_number) == ("Batman #50", "Batman (2016)", "50")
    assert (batman.maker, batman.status, batman.source_id) == ("Tom King", "read", "B07D1")
    assert batman.data == {"format": "Digital", "file": "Kindle"}
    assert (hawkeye.title, hawkeye.series_number) == ("Hawkeye Vol. 1: My Life as a Weapon", "1")
    assert (hawkeye.maker, hawkeye.status) == ("Matt Fraction", "reading")
    assert (watchmen.title, watchmen.series, watchmen.status) == ("Watchmen (2019 Edition)", "", None)
    assert (saga.group, saga.owned, saga.status) == ("Comics: kindle unlimited", False, None)
    assert (piranesi.maker, piranesi.data["format"], piranesi.kind) == ("Susanna Clarke", "Ebook", "books")


@pytest.mark.parametrize(("lines", "added"), [(slice(5), 3), (slice(4, 5), 0)])
def test_only_bought_comics_are_ticked(client, people, comics, lines, added):
    head, *rest = KINDLE.splitlines(keepends=True)
    client.force_login(people["robin"])
    upload = SimpleUploadedFile("kindle-library.csv", (head + "".join(rest[lines])).encode())
    page = client.post(reverse("import", args=[comics.pk]), {"files": [upload]}, follow=True)
    lists = {row["name"]: row["ticked"] for row in page.context["lists"]}
    assert lists.pop("Ebooks: purchase") is False
    assert lists == ({"Comics: purchase": True, "Comics: kindle unlimited": False} if added else {})
    assert "Ebooks: purchase" not in [row["name"] for row in page.context["wishable"]]
    address = page.redirect_chain[-1][0]
    client.post(address, {"save": 1, "list": [name for name, ticked in lists.items() if ticked]})
    assert comics.items.count() == added


def test_a_plain_list_of_titles_has_the_numbers_in_them():
    file = File(b"ASIN,Title,Authors,PurchaseDate\nB1,Batman (2016-) #50 (English Edition),Tom King,2018-07-04\n")
    record = read_spreadsheet(file.table, "comics").records[0]
    assert (record.title, record.series, record.series_number) == ("Batman #50", "Batman (2016)", "50")
    assert (record.maker, record.acquired_on) == ("Tom King", date(2018, 7, 4))


def test_a_comic_file():
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as made:
        made.writestr("pages/10.jpg", b"ten")
        made.writestr("pages/2.jpg", b"two")
        made.writestr("ComicInfo.xml", """<ComicInfo><Series>Ms. Marvel</Series><Number>1</Number><Volume>2014</Volume>
            <Year>2014</Year><Month>4</Month><Day>-1</Day><Writer>G. Willow Wilson</Writer><PageCount>23</PageCount>
            <LanguageISO>en-US</LanguageISO><GTIN>75960608936900111</GTIN><AgeRating>Unknown</AgeRating>
            <Publisher>Marvel</Publisher></ComicInfo>""")  # fmt: skip
    file = File(packed.getvalue())
    assert ComicFiles().recognises(file)
    record = ComicFiles().read_file(file).records[0]
    assert (record.title, record.series, record.identifier) == ("Ms. Marvel #1", "Ms. Marvel (2014)", UPC)
    assert record.data == {
        "format": "Digital", "file": "CBZ", "publisher": "Marvel", "published": "2014-04", "pages": 23,
        "language": "English",
    }  # fmt: skip
    assert record.cover == b"two"


# ---- someone's collection at Metron


@pytest.fixture
def account(monkeypatch, people, comics):
    """A collection at Metron, that behaves as its source code says."""
    there = {}

    def request(method, url, json=None, params=None, headers=None, **_):
        what = url.removeprefix("https://metron.cloud/api/").strip("/")
        assert headers["Authorization"] == "Bearer tok"
        if what == "collection":
            return Answer({"next": None, "results": list(there.values())})
        if what == "issue":
            return Answer({"results": [LISTED] if params.get("upc") == UPC else []})
        request.sent.append((method, what, json))
        if method == "PATCH":
            one = next(one for one in there.values() if what == f"collection/{one['id']}")
            one["rating"] = json["rating"]
            return Answer(one)
        one = there.setdefault(json["issue_id"], {
            "id": 900 + json["issue_id"], "user": {"id": 1, "username": "robin"}, "issue": LISTED,
            "quantity": json.get("quantity", 1), "book_format": json.get("book_format", "PRINT").title(),
            "grade": None, "grading_company": "", "purchase_date": None, "is_read": False, "read_dates": [],
            "read_count": 0, "rating": None,
        })  # fmt: skip
        if what.endswith("scrobble"):
            one["is_read"] = True
            one["read_dates"].append({"id": 1, "read_date": json["date_read"]})
        return Answer(one, 201)

    request.sent, request.there = [], there
    monkeypatch.setattr(requests, "request", request)
    held = Connection.objects.create(service="metron-collection", user=people["robin"], secret="tok")
    request.link = Link.objects.create(connection=held, next_at=timezone.now())
    request.link.synced.create(collection=comics, add="owned", send=True)
    return request


@pytest.fixture
def ms_marvel(people, comics):
    return Item.objects.create(
        collection=comics, title="Ms. Marvel #1", identifier=UPC, copies=2, added_by=people["robin"],
        data={"format": "Digital"},
    )  # fmt: skip


def _sync(link):
    syncing.sync(link)
    link.refresh_from_db()
    assert not link.problem


def test_what_someone_has_goes_to_metron_once(account, people, ms_marvel):
    _sync(account.link)
    assert account.sent == [("POST", "collection/add", {"issue_id": 71, "quantity": 2, "book_format": "DIGITAL"})]
    for _ in range(3):
        _sync(account.link)
    assert len(account.sent) == 1 and OutsideId.objects.get().remote_id == "71"


def test_reads_and_ratings_go_both_ways(account, people, comics, ms_marvel):
    mine = Personal.objects.create(
        item=ms_marvel, user=people["robin"], status="reading", rating=Decimal("4.5"),
        reads=[{"finished": "2026-05-01"}],
    )  # fmt: skip
    for _ in range(3):
        _sync(account.link)
    # Metron has no place for reading halfway, and only whole stars. Neither comes back as a change.
    mine.refresh_from_db()
    assert (mine.status, mine.rating) == ("reading", Decimal("4.5"))
    assert account.there[71]["rating"] == 4 and len(account.there[71]["read_dates"]) == 1
    sent = len(account.sent)
    account.there[71]["rating"] = 2
    account.there[71]["read_dates"].append({"id": 2, "read_date": "2026-06-01T10:00:00Z"})
    _sync(account.link)
    mine.refresh_from_db()
    assert (mine.status, mine.rating) == ("read", 2) and [read["finished"] for read in mine.reads] == [
        "2026-05-01",
        "2026-06-01",
    ]
    assert len(account.sent) == sent


def test_what_is_only_there_is_added(account, comics):
    account.there[71] = {
        "id": 971, "user": {"username": "robin"}, "issue": LISTED, "quantity": 1, "book_format": "Print",
        "grade": 9.8, "grading_company": "CGC (Certified Guaranty Company)", "purchase_date": "2020-01-02",
        "is_read": False, "read_dates": [], "read_count": 0, "rating": None,
    }  # fmt: skip
    _sync(account.link)
    item = comics.items.get()
    assert (item.title, item.series, item.data["grade"], item.data["graded_by"]) == (
        "Ms. Marvel #1", "Ms. Marvel (2014)", "9.8", "CGC",
    )  # fmt: skip
    assert item.acquired_on == date(2020, 1, 2) and not account.sent


def test_someone_elses_comic_is_not_put_in_the_collection(account, people, comics, ms_marvel):
    Item.objects.filter(pk=ms_marvel.pk).update(owner=people["sam"])
    Personal.objects.create(item=ms_marvel, user=people["robin"], status="read")
    _sync(account.link)
    assert not account.sent
