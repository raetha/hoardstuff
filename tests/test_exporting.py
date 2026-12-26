import csv
import io
import json
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal

import openpyxl
import pytest
import yaml
from django.urls import reverse
from PIL import Image

from hoardstuff import importing
from hoardstuff.exporting import formats
from hoardstuff.inventory import covers, details, places
from hoardstuff.inventory.models import Collection, CollectionType, Item, PersonalType

# What an Item has that an export leaves out, and why it may. A new column has to be exported or named here.
LEFT_OUT = {
    "collection": "the item is inside it",
    "box": "only there for what is in a box set: see test_boxes.py",
    "cover": "the picture marked as the cover",
    "cover_color": "worked out from the cover",
    "spine": "a file beside the pictures: see test_spines.py",
    "spine_ratio": "worked out from the spine",
    "spine_own": "only for asking the source again",
    "spine_asked_at": "the same",
    "gone": "only for what was sold, given away or lost: see test_removing.py",
    "gone_on": "the same",
    "gone_to": "the same",
    "gone_for": "the same",
    "binned_at": "what is in the bin is never exported",
    "binned_by": "the same",
    "retry_at": "only for asking the source again",
    "card_key": "worked out from the source, or the set and number",
    "sort_title": "worked out from the title",
    "series_key": "worked out from the series",
    "series_place": "worked out from the number in the series",
    "search_text": "worked out from the rest",
    "private_text": "worked out from the rest",
    "work_key": "worked out from the title and maker, or what same_as says",
}
ELSEWHERE = {
    "data": "details", "source_id": "source", "source_url": "source", "checked_at": "source",
    "synced": "source", "edited": "source",
}  # fmt: skip


@pytest.fixture
def full(shelf, book, people):
    """A book with something in every field, also one that Robin added."""
    PersonalType.objects.create(
        user=people["robin"], type=shelf.type,
        fields=[
            {"key": "my-lent", "label": "Lent to", "kind": "text"},
            {"key": "my-notes", "label": "Notes", "kind": "long"},
        ],
    )  # fmt: skip
    book.data |= {"my-lent": "Sam", "my-notes": "Mine", "subjects": ["Dragons", "Hobbits"]}
    book.series, book.series_number = "Middle-earth", "1"
    book.amazon = "amazon.co.uk/dp/0261102214"
    book.owner, book.condition, book.copies = people["robin"], "fine", 2
    book.signed_by, book.acquired_on = "The author", date(2024, 5, 1)
    book.store, book.price, book.notes = "Blackwell's", Decimal("12.50"), "First line\nSecond, line"
    book.value, book.valued_on = Decimal(4321), date(2025, 6, 7)
    book.place = places.from_text("Study > Shelf 2", people["robin"])
    book.source, book.source_id, book.source_url = "openlibrary", "OL1M", "https://openlibrary.org/books/OL1M"
    book.checked_at = datetime(2026, 1, 2, tzinfo=datetime.now().astimezone().tzinfo)
    book.synced, book.edited = {"title": "The hobbit"}, ["title"]
    book.same_as = "thehobbit|jrrtolkien"
    book.save()
    with details.changing(book, by=people["robin"]):
        book.year = 1938
    return book


@pytest.fixture
def get(client):
    def ask(person, *shelves, kind="json", **more):
        client.force_login(person)
        return client.get(
            reverse("export_file"), {"collection": [shelf.pk for shelf in shelves], "format": kind, **more}
        )

    return ask


def rows(content: bytes) -> list[dict]:
    return list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline="")))


def test_json_has_everything(full, shelf, people, get):
    answer = get(people["robin"], shelf)
    assert 'filename="hoardstuff-robins-books-' in answer["Content-Disposition"]
    assert "no-store" in answer["Cache-Control"]
    [found] = json.loads(answer.content)["collections"]
    [thing] = found["items"]
    missing = {field.name for field in Item._meta.concrete_fields if ELSEWHERE.get(field.name, field.name) not in thing}
    assert missing == set(LEFT_OUT)
    assert thing["details"] == {
        "format": "Hardcover", "pages": 310, "subjects": ["Dragons", "Hobbits"], "my-lent": "Sam", "my-notes": "Mine",
    }  # fmt: skip
    assert thing["place"] == ["Study", "Shelf 2"] and thing["price"] == 12.5 and thing["acquired_on"] == "2024-05-01"
    assert thing["source"]["says"] == {"title": "The hobbit"} and "title" in thing["source"]["changed_here"]
    assert (
        thing["history"][0]["changes"] == {"year": {"was": 1937, "now": 1938}} and thing["history"][0]["by"] == "Robin"
    )
    # Every detail that is there is explained.
    names = {field["name"]: field for field in found["fields"]}
    assert {f"details.{key}" for key in thing["details"]} <= set(names)
    assert names["details.my-lent"]["added_by_owner"] and "added_by_owner" not in names["details.pages"]


def test_yaml_says_the_same(full, shelf, people, get):
    as_json, as_yaml = (get(people["robin"], shelf, kind=kind).content for kind in ("json", "yaml"))
    first, second = json.loads(as_json), yaml.safe_load(as_yaml)
    first.pop("made_at"), second.pop("made_at")
    assert first == second


def test_a_spreadsheet_has_a_column_for_every_field(full, shelf, people, get):
    [row] = rows(get(people["robin"], shelf, kind="csv").content)
    fields = details.fields_of(shelf)
    assert {f"{field.label} ({field.unit})" if field.unit else field.label for field in fields} <= set(row)
    assert row["Lent to"] == "Sam" and row["Subjects"] == "Dragons, Hobbits"
    # Robin's own field has the same name as one of ours, and both are there.
    assert row["Notes"] == "First line\nSecond, line" and row["Notes (2)"] == "Mine"
    assert (row["Condition"], row["Signed"], row["Where it is"]) == ("Like new", "Yes", "Study > Shelf 2")


def test_excel_keeps_numbers_and_dates(full, shelf, people, get):
    book = openpyxl.load_workbook(io.BytesIO(get(people["robin"], shelf, kind="xlsx").content))
    headings, values = book["Robin's books"].iter_rows(values_only=True)
    row = dict(zip(headings, values, strict=True))
    assert row["Paid"] == 12.5 and row["Got it on"] == datetime(2024, 5, 1) and row["Pages"] == 310
    assert row["Barcode or number"] == full.identifier and isinstance(row["Added"], datetime)


def test_what_is_exported_can_be_read_back(full, shelf, people, get):
    full.title = "=1+1"
    full.save()
    [record] = importing.read(get(people["robin"], shelf, kind="csv").content, "books").records
    assert (record.title, record.maker, record.year) == ("=1+1", full.maker, 1938)
    assert (record.identifier, record.series, record.copies) == (full.identifier, "Middle-earth", 2)
    assert (record.location, record.store, record.price) == ("Study > Shelf 2", "Blackwell's", Decimal("12.50"))
    assert record.acquired_on == date(2024, 5, 1) and record.notes == full.notes
    assert record.data["pages"] == 310


@pytest.mark.django_db
def test_every_built_in_field_is_read_back(people, get):
    for kind in CollectionType.objects.filter(builtin=True):
        shelf = Collection.objects.create(owner=people["sam"], name=kind.name, type=kind)
        shelf.items.create(title="One")
        headings = list(rows(get(people["sam"], shelf, kind="csv").content)[0])
        guessed = importing.spreadsheet.guess(headings, kind.lookup)
        assert {f"data.{field['key']}" for field in kind.fields} <= set(guessed.values()), kind


def test_formulas_stay_text(book, shelf, people, get):
    book.title, book.notes = '=HYPERLINK("https://example.org")', "-5"
    book.save()
    [row] = rows(get(people["robin"], shelf, kind="csv").content)
    assert row["Title"] == "'" + book.title and row["Notes"] == "'-5"
    sheet = openpyxl.load_workbook(io.BytesIO(get(people["robin"], shelf, kind="xlsx").content)).active
    assert sheet["A2"].value == book.title and sheet["A2"].data_type != "f"


# ---- who gets what


def test_what_you_make_of_it_is_only_in_your_own_export(book, shelf, people, get):
    reads = [{"started": "2026-01-02", "finished": "2026-02-03"}]
    book.personal.create(user=people["robin"], status="read", rating=Decimal("4.5"), review="Good", reads=reads)
    book.personal.create(user=people["sam"], status="stopped", review="Sam's secret")
    content = get(people["robin"], shelf, kind="json").content
    [thing] = json.loads(content)["collections"][0]["items"]
    assert thing["yours"]["status"] == "read" and thing["yours"]["reads"] == reads and b"secret" not in content
    content = get(people["robin"], shelf, kind="csv").content
    [row] = rows(content)
    assert (row["My status"], row["My rating"], row["Last finished"]) == ("Read", "4.5", "2026-02-03")
    [record] = importing.read(content, "books").records
    assert (float(record.rating), record.review) == (4.5, "Good")


def test_only_what_someone_can_see(full, shelf, people, get, client):
    assert get(people["sam"], shelf).status_code == 404
    assert client.get(reverse("collection_export", args=[shelf.pk])).status_code == 404
    # One of the two being hers doesn't let the other through.
    own = Collection.objects.create(owner=people["sam"], name="Sam's", type=shelf.type)
    assert get(people["sam"], own, shelf).status_code == 404
    client.logout()
    assert client.get(reverse("export_file"), {"collection": shelf.pk, "format": "json"}).status_code == 302


@pytest.mark.parametrize("role", ["viewer", "manager"])
@pytest.mark.parametrize("kind", ["json", "yaml", "csv", "xlsx"])
def test_a_place_is_only_for_its_holder(full, shelf, people, get, role, kind):
    shelf.memberships.create(user=people["sam"], role=role)
    content = get(people["sam"], shelf, kind=kind).content
    if kind == "xlsx":
        with zipfile.ZipFile(io.BytesIO(content)) as whole:
            content = b"".join(whole.read(name) for name in whole.namelist())
    assert b"The Hobbit" in content and b"Shelf 2" not in content and b"Study" not in content


def test_the_familys_places_are_for_the_family(full, shelf, people, family, get):
    full.place = places.from_text("Hall", family)
    full.save()
    shelf.memberships.create(user=people["sam"], role="viewer")
    [thing] = json.loads(get(people["sam"], shelf).content)["collections"][0]["items"]
    assert thing["place"] == ["Hall"]
    # Robin isn't in that family, so not even the book's owner is told.
    assert "place" not in json.loads(get(people["robin"], shelf).content)["collections"][0]["items"][0]


def test_history_and_sharing_are_not_for_viewers(full, shelf, people, get):
    shelf.public_token = "a-secret-address"
    shelf.save()
    shelf.memberships.create(user=people["sam"], role="viewer")
    [found] = json.loads(get(people["sam"], shelf).content)["collections"]
    assert "shared" not in found and "history" not in found["items"][0]
    assert "same_as" not in found["items"][0]
    assert set(found["items"][0]["source"]) == {"key", "name", "id", "url"}
    mine = get(people["robin"], shelf).content
    assert json.loads(mine)["collections"][0]["shared"] == [{"with": "Sam", "kind": "person", "role": "viewer"}]
    assert b"a-secret-address" not in mine


def test_someone_elses_fields_stay_behind(book, shelf, people, get):
    """A thing keeps the values of fields its collection doesn't have, which nobody sees there."""
    book.data |= {"my-secret": "Hidden"}
    book.save()
    book.changes.create(by=people["alex"], values={"data.my-secret": [None, "Hidden"]})
    assert b"Hidden" not in get(people["robin"], shelf).content


# ---- several, and pictures


def test_several_collections(book, shelf, people, get):
    history, other = (
        Collection.objects.create(owner=people["robin"], name=name, type=shelf.type)
        for name in ("History", "ROBIN'S BOOKS")
    )
    everything = (shelf, history, other)
    assert len(json.loads(get(people["robin"], *everything).content)["collections"]) == 3
    sheets = openpyxl.load_workbook(io.BytesIO(get(people["robin"], *everything, kind="xlsx").content)).sheetnames
    assert len(sheets) == 3 and "History" not in sheets
    whole = zipfile.ZipFile(io.BytesIO(get(people["robin"], *everything, kind="csv").getvalue()))
    assert whole.testzip() is None
    assert set(whole.namelist()) == {"history.csv", "robins-books.csv", "robins-books (2).csv"}


def test_pictures_come_along(book, shelf, people, picture, get):
    added = covers.add(book, covers.read(picture()), by=people["robin"], caption="Front")
    covers.choose(book, added)
    book.save()
    gone = covers.add(book, covers.read(picture()), by=people["robin"])
    covers.remove(gone.name)
    whole = zipfile.ZipFile(io.BytesIO(get(people["robin"], shelf, pictures=1).getvalue()))
    [sheet] = [name for name in whole.namelist() if name.endswith(".json")]
    first, second = json.loads(whole.read(sheet))["collections"][0]["items"][0]["pictures"]
    assert first["cover"] and first["caption"] == "Front" and "file" not in second
    assert Image.open(io.BytesIO(whole.read(first["file"]))).size == (first["width"], first["height"])
    # Without them, what is known about them is still there.
    assert "file" not in json.loads(get(people["robin"], shelf).content)["collections"][0]["items"][0]["pictures"][0]


@pytest.mark.parametrize(
    ("name", "sheet"),
    [
        ("Films: 4K/HD?", "Films  4K HD"),
        ("'Quoted'", "Quoted"),
        ("history", "History collection"),
        ("[]", "Collection"),
    ],
)
def test_sheet_names(name, sheet):
    assert formats._sheet_name(name, set()) == sheet


def test_long_sheet_names_stay_apart():
    taken = set()
    names = [formats._sheet_name("A" * 40, taken) for _ in range(12)]
    assert len(set(names)) == 12 and max(map(len, names)) == 31


def test_odd_values_in_excel(book, shelf, people, get):
    book.notes, book.acquired_on = "x\x07" * 40_000, date(1850, 1, 1)
    book.save()
    sheet = openpyxl.load_workbook(io.BytesIO(get(people["robin"], shelf, kind="xlsx").content)).active
    row = dict(zip(*sheet.iter_rows(values_only=True), strict=True))
    assert len(row["Notes"]) == formats.LONGEST_CELL and row["Got it on"] == "1850-01-01"


# ---- the pages


def test_the_page(book, shelf, people, client):
    client.force_login(people["robin"])
    page = client.get(reverse("collection", args=[shelf.pk])).text
    assert reverse("collection_export", args=[shelf.pk]) in page
    assert f'name="collection" value="{shelf.pk}"' in client.get(reverse("collection_export", args=[shelf.pk])).text
    assert shelf.name in client.get(reverse("export")).text.replace("&#x27;", "'")
    assert client.get(reverse("export_file")).status_code == 302
    assert client.get(reverse("export_file"), {"collection": shelf.pk, "format": "exe"}).status_code == 404


def test_no_export_on_a_public_page(book, shelf, client):
    shelf.public_token = "public"
    shelf.save()
    assert "export" not in client.get(reverse("public", args=["public"])).text.lower()


# ---- what isn't for everyone


def _shared(shelf, people, role="viewer"):
    shelf.memberships.create(user=people["sam"], role=role)


@pytest.mark.parametrize("kind", ["json", "yaml", "csv", "xlsx", "goodreads"])
def test_others_get_only_the_basics(full, shelf, people, get, kind):
    PersonalType.objects.update(fields=[{"key": "my-lent", "label": "Lent to", "kind": "text", "private": True}])
    _shared(shelf, people, "member")
    content = get(people["sam"], shelf, kind=kind).content
    if kind == "xlsx":
        with zipfile.ZipFile(io.BytesIO(content)) as whole:
            content = b"".join(whole.read(name) for name in whole.namelist())
    assert b"The Hobbit" in content
    for secret in (b"Blackwell", b"12.5", b"2024-05-01", b"4321", b"2025-06-07", b"Second, line", b">45413<"):
        # Not the middle of a time: Excel writes 10:22:15 as .43212.
        assert not re.search(rb"(?<!\d)(?<!\d[.:])" + re.escape(secret), content), secret
    if kind == "json":
        [found] = json.loads(content)["collections"]
        assert found["items"][0]["details"]["pages"] == 310 and "my-lent" not in found["items"][0]["details"]
        assert set(found["left_out"]) == {
            "acquired_on", "store", "price", "value", "valued_on", "notes", "details.my-lent",
        }  # fmt: skip
    if kind == "csv":
        assert "Paid" not in rows(content)[0] and "Lent to" not in rows(content)[0]


def test_a_manager_and_the_things_owner_get_all_of_it(full, shelf, people, get):
    _shared(shelf, people, "manager")
    assert json.loads(get(people["sam"], shelf).content)["collections"][0]["items"][0]["price"] == 12.5
    shelf.memberships.update(role="member")
    shelf.items.create(title="Sam's own", owner=people["sam"], price=3, store="Attic sale", notes="Mine")
    [found] = json.loads(get(people["sam"], shelf).content)["collections"]
    own, other = sorted(found["items"], key=lambda thing: thing["title"])
    assert own["price"] == 3 and own["notes"] == "Mine" and "price" not in other


def test_only_my_own_things(full, shelf, people, get, client):
    _shared(shelf, people, "member")
    shelf.items.create(title="Sam's own", owner=people["sam"], price=3)
    joint = Collection.objects.create(owner=people["sam"], name="Ours", type=shelf.type, joint=True)
    joint.items.create(title="Everyone's")
    joint.items.create(title="Sam's too", owner=people["sam"])
    [first, second] = json.loads(get(people["sam"], shelf, joint, mine=1).content)["collections"]
    assert [t["title"] for shelf in (first, second) for t in shelf["items"]] in (
        ["Sam's own", "Sam's too"], ["Sam's too", "Sam's own"],
    )  # fmt: skip
    assert "left_out" not in first and "left_out" not in second
    page = client.get(reverse("export_mine")).text
    assert "1 yours" in page and shelf.name.replace("'", "&#x27;") in page
    # Robin has nothing in there of their own but the book.
    [found] = json.loads(get(people["robin"], shelf, mine=1).content)["collections"]
    assert [thing["title"] for thing in found["items"]] == ["The Hobbit"]


def test_nothing_of_mine(full, shelf, people, get):
    _shared(shelf, people)
    assert get(people["sam"], shelf, mine=1)["Location"] == reverse("export_mine")


# ---- formats that others know


def test_a_program_that_knows_schema_org_understands_it(full, shelf, people, get):
    from pyld import jsonld

    expanded = jsonld.expand(json.loads(get(people["robin"], shelf).content))
    schema = "https://schema.org/"
    [shelf_found] = expanded[0][f"{schema}hasPart"]
    [thing] = shelf_found[f"{schema}hasPart"]
    assert thing["@type"] == [f"{schema}Book", f"{schema}Product"]
    said = {name: thing[schema + name][0].get("@value") for name in ("name", "author", "isbn", "numberOfPages")}
    assert said == {
        "name": "The Hobbit", "author": "J. R. R. Tolkien", "isbn": full.identifier, "numberOfPages": 310,
    }  # fmt: skip
    # What someone added themselves keeps its name.
    assert any(name.endswith("#my-lent") for name in thing)


def test_goodreads_list(full, shelf, people, get):
    full.personal.create(
        user=people["robin"], status="read", rating=4, review="Good", times=1, reads=[{"finished": "2026-02-03"}]
    )
    [record] = importing.read(get(people["robin"], shelf, kind="goodreads").content, "books").records
    assert (record.title, record.series, record.series_number) == ("The Hobbit", "Middle-earth", "1")
    assert (record.maker, record.year, record.identifier) == (full.maker, 1938, full.identifier)
    assert (record.status, record.rating, record.review) == ("read", 4, "Good")
    assert record.reads[0].finished == date(2026, 2, 3) and record.copies == 2
    assert record.notes == full.notes


def test_goodreads_is_only_for_books(people, get):
    films = Collection.objects.create(owner=people["sam"], name="Films", type=CollectionType.objects.get(slug="dvds"))
    films.items.create(title="Alien")
    assert get(people["sam"], films, kind="goodreads").status_code == 302


def test_json_is_read_back_in(full, shelf, people, picture, get, client):
    covers.choose(full, covers.add(full, covers.read(picture()), by=people["robin"]))
    full.save()
    full.personal.create(user=people["robin"], status="reading", pages_read=20)
    for more in ({}, {"pictures": 1}):
        [record] = importing.read(get(people["robin"], shelf, **more).getvalue(), "books").records
        assert (record.title, record.maker, record.year) == ("The Hobbit", full.maker, 1938)
        assert (record.price, record.store, record.notes) == (Decimal("12.5"), full.store, full.notes)
        assert record.acquired_on == full.acquired_on and record.location == "Study > Shelf 2"
        assert (record.signed_by, record.condition, record.group) == ("The author", "fine", shelf.name)
        assert record.data["pages"] == 310 and record.status == "reading" and record.pages_read == 20
        assert bool(record.cover) == bool(more)
    target = Collection.objects.create(owner=people["robin"], name="New", type=shelf.type)
    from hoardstuff.importing.saving import bring_in

    [added] = bring_in(target, [("hoardstuff", record)], by=people["robin"]).added
    added = Item.objects.get(pk=added.pk)
    assert added.signed and added.signed_by == "The author" and added.cover and added.price == Decimal("12.50")


def test_an_export_from_a_newer_server(full, shelf, people, get):
    content = get(people["robin"], shelf).content.replace(b'"format_version": 1', b'"format_version": 99')
    with pytest.raises(importing.BadFile, match="newer"):
        importing.read(content, "books")
