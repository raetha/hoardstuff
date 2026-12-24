"""Having the same thing more than once: with a count, as things of their own, and in someone else's collection."""

import csv
import io
import re
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from hoardstuff.exporting.formats import as_goodreads
from hoardstuff.exporting.gather import Export
from hoardstuff.files.keeping import add as keep
from hoardstuff.importing.saving import bring_in
from hoardstuff.inventory import copies, covers
from hoardstuff.inventory.access import shelves_of
from hoardstuff.inventory.models import Collection, Item, Place
from hoardstuff.lending.models import Loan
from hoardstuff.lists.keeping import favorites_of, put
from hoardstuff.lookup import Candidate, Result
from hoardstuff.plugins import Record, Status
from hoardstuff.tracking import syncing
from hoardstuff.tracking.models import Personal

from .test_linking import link, shelfie  # noqa: F401

ISBN = "9780261102217"
HOBBIT = {"title": "The Hobbit", "maker": "J. R. R. Tolkien", "identifier": ISBN}


@pytest.fixture(autouse=True)
def _own_folder(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def club(people, shelf):
    """Sam's books, where Robin adds things too, and everyone looks after their own."""
    club = Collection.objects.create(owner=people["sam"], name="Book club", type=shelf.type)
    club.memberships.create(user=people["robin"], role="member")
    return club


@pytest.fixture
def sams(club):
    """The book that Robin has too."""
    return Item.objects.create(
        collection=club, condition="worn", price=7, store="Secret shop", notes="Hush", **HOBBIT,
        data={"format": "Hardcover"},
    )  # fmt: skip


@pytest.fixture
def robin(client, people):
    client.force_login(people["robin"])
    return client


@pytest.mark.parametrize(
    ("one", "other", "are"),
    [
        ({}, {}, True),
        ({"identifier": ISBN}, {}, True),
        ({"identifier": ISBN}, {"identifier": "9780441013593"}, False),
        ({"identifier": ISBN, "title": "Hobbit, The"}, {"identifier": ISBN}, True),
        ({"title": "Bilbo"}, {}, False),
        ({"data": {"format": "Hardcover"}}, {"data": {"format": "Ebook"}}, False),
        ({"data": {"format": "Hardcover"}}, {}, True),
        ({"year": 1937}, {"year": 1951}, False),
        ({"source": "tmdb", "source_id": "movie/1"}, {"source": "tmdb", "source_id": "movie/1"}, True),
        # Two films from one box, both scanned with the barcode on it.
        (
            {"source": "tmdb", "source_id": "movie/1", "identifier": "5051892002172"},
            {"source": "tmdb", "source_id": "movie/2", "identifier": "5051892002172"},
            False,
        ),
        ({"same_as": "apart|1"}, {}, False),
    ],
)
def test_what_counts_as_the_same_thing(shelf, one, other, are):
    first, second = (
        Item.objects.create(collection=shelf, **{"title": "The Hobbit", "maker": "Tolkien"} | said)
        for said in (one, other)
    )
    assert copies.same(first, second) is copies.same(second, first) is are
    copies.mark([first, second])
    assert first.again is second.again is are
    assert not first.elsewhere


def test_things_nobody_can_tell_apart_are_not_taken_for_copies(shelf):
    items = [Item.objects.create(collection=shelf, title="Poems") for _ in range(2)]
    copies.mark(items)
    assert not copies.same(*items) and not items[0].again


def test_a_page_tells_copies_from_other_editions(robin, people, shelf, book, sams):
    ebook = Item.objects.create(collection=shelf, title=book.title, maker=book.maker, data={"format": "Ebook"})
    book.identifier = ISBN
    book.save()
    Personal.objects.create(item=sams, user=people["robin"], status="read")
    Personal.objects.create(item=sams, user=people["sam"], status="stopped")
    page = robin.get(reverse("item", args=[book.pk]))
    assert (page.context["twins"], page.context["editions"]) == ([sams], [ebook])
    assert "Sam&#x27;s</a>" in page.text and "You said: read" in page.text and "gave up" not in page.text


def test_someone_elses_copy_keeps_its_secrets(robin, people, book, sams):
    book.identifier = ISBN
    book.save()
    sams.place = Place.objects.create(name="Sam's attic", user=people["sam"])
    sams.save()
    for address in (reverse("item", args=[book.pk]), reverse("search") + "?q=hobbit&again=others"):
        text = robin.get(address).text
        assert "Book club" in text
        assert not any(secret in text for secret in ("Secret shop", "Hush", "attic"))


def test_nobody_hears_of_a_copy_they_cannot_see(client, people, shelf, book, sams, monkeypatch):
    sams.collection.memberships.all().delete()
    book.identifier = ISBN
    book.save()
    client.force_login(people["robin"])
    monkeypatch.setattr(
        "hoardstuff.lookup.find", lambda *a, **k: Result("x", 1, None, [Candidate("X", "x", identifier=ISBN)])
    )
    for address in (
        reverse("item", args=[book.pk]),
        reverse("search") + "?again=others",
        reverse("item_find", args=[shelf.pk]) + "?q=hobbit",
    ):
        page = re.sub(r'name="csrfmiddlewaretoken" value="\w+"', "", client.get(address).text)  # random letters
        assert "Book club" not in page and "Sam" not in page
    assert client.get(reverse("item_new", args=[shelf.pk]), {"copy_of": sams.pk}).status_code == 404
    for name in ("item_one_more", "item_apart"):
        assert client.post(reverse(name, args=[sams.pk])).status_code == 404


def test_a_public_page_says_nothing_of_copies(client, shelf, book, sams):
    shelf.public_token = "a-public-token"
    shelf.save()
    Item.objects.filter(pk=book.pk).update(identifier=ISBN, copies=3)
    for view in ("shelf", "covers", "list", "editions"):
        text = client.get(reverse("public", args=[shelf.public_token]), {"view": view}).text
        assert "3 copies" not in text and "Sam" not in text
    text = client.get(reverse("public_item", args=[shelf.public_token, book.pk])).text
    assert "copies" not in text and "Another copy" not in text and "Book club" not in text


# ---- adding


def _look(client, shelf, monkeypatch, **more):
    found = Candidate("The Hobbit", "openlibrary", source_id="OL1M", identifier=ISBN, exact=True, **more)
    monkeypatch.setattr("hoardstuff.lookup.find", lambda *a, **k: Result(ISBN, 1, ISBN, [found]))
    page = client.get(reverse("item_find", args=[shelf.pk]), {"q": ISBN}, headers={"X-Fragment": "1"})
    return page, page.context["result"].candidates[0]


def test_scanning_says_who_has_it_and_where(robin, people, shelf, club, sams, monkeypatch):
    page, found = _look(robin, shelf, monkeypatch)
    assert found.owned is None and found.others == [sams]
    assert "Sam has it in Book club" in page.text and "data-certain" in page.text
    # A friend's copy in the same collection doesn't stop someone from adding their own.
    page, found = _look(robin, club, monkeypatch)
    assert found.owned is None and "Sam has it in here" in page.text and "data-certain" in page.text
    mine = Item.objects.create(collection=club, owner=people["robin"], **HOBBIT)
    page, found = _look(robin, club, monkeypatch)
    assert (found.owned, found.one_more, found.others) == (mine, True, [sams])
    assert "You already have this" in page.text and "data-certain" not in page.text


def test_one_more_copy_is_counted(robin, shelf, book, sams):
    url = reverse("item_one_more", args=[book.pk])
    assert "That makes 2 copies" in robin.post(url, {"adding": 1}, headers={"X-Popup": "1"}).text
    assert robin.post(url, {"adding": 1}).url == reverse("item_find", args=[shelf.pk])
    assert robin.post(url).url == reverse("item", args=[book.pk])
    book.refresh_from_db()
    assert book.copies == 4 and shelf.items.count() == 1
    assert robin.post(reverse("item_one_more", args=[sams.pk])).status_code == 403
    assert robin.get(url).status_code == 405


def test_another_edition_is_not_counted_as_one_more(robin, shelf, monkeypatch):
    Item.objects.create(collection=shelf, title="X", source="openlibrary", source_id="OL1M", identifier="9780441013593")
    _, found = _look(robin, shelf, monkeypatch)
    assert found.owned and not found.one_more


def test_asking_who_has_it_takes_one_query_for_all_results(people, shelf, book, sams):
    found = [Candidate(str(n), "openlibrary", source_id=f"OL{n}M", identifier=ISBN) for n in range(20)]
    shelves = shelves_of(people["robin"])
    with CaptureQueriesContext(
        connection,
    ) as asked:
        copies.find(people["robin"], shelf, shelves, found, None)
    assert len([q for q in asked if "inventory_item" in q["sql"]]) == 1


# ---- copies that differ


def test_one_of_several_copies_can_differ(robin, people, shelf, book, picture):
    covers.choose(book, covers.add(book, covers.read(picture()), by=people["robin"]))
    book.copies, book.price, book.notes, book.source = 3, Decimal("10.00"), "All three", "openlibrary"
    book.save()
    answer = robin.post(reverse("item_apart", args=[book.pk]))
    apart = shelf.items.exclude(pk=book.pk).get()
    assert answer.url == reverse("item_edit", args=[apart.pk])
    book.refresh_from_db()
    assert (book.copies, book.price, apart.copies, apart.price) == (2, Decimal("6.67"), 1, Decimal("3.33"))
    assert (apart.identifier, apart.notes, apart.source, apart.data) == (
        book.identifier, "All three", "openlibrary", book.data,
    )  # fmt: skip
    # Its cover is a file of its own, which stays when the other thing goes.
    assert apart.cover and apart.cover != book.cover and apart.pictures.count() == 1
    book.delete()
    assert robin.get(reverse("item_cover", args=[apart.pk, apart.cover])).status_code == 200
    robin.post(reverse("item_apart", args=[apart.pk]))
    assert shelf.items.count() == 1


def test_adding_a_copy_that_differs(robin, people, club, sams, picture):
    covers.show(sams, covers.add(sams, covers.read(picture()), source_url="https://covers.example/1"))
    sams.source, sams.source_id, sams.synced = "openlibrary", "OL1M", {"title": "The Hobbit"}
    sams.signed_by, sams.same_as = "Tolkien", "something of Sam's"
    sams.save()
    url = reverse("item_new", args=[club.pk])
    page = robin.get(url, {"copy_of": sams.pk})
    assert page.context["form"]["title"].value() == "The Hobbit"
    assert not any(secret in page.text for secret in ("Secret shop", "Hush", "something of"))
    said = {"title": "The Hobbit", "maker": HOBBIT["maker"], "identifier": ISBN, "data_format": "Hardcover"}
    robin.post(url, {**said, "copy_of": sams.pk, "save": 1, "copies": 1, "condition": "new"})
    mine = club.items.get(owner=people["robin"])
    assert (mine.source, mine.source_id, mine.condition, mine.edited) == ("openlibrary", "OL1M", "new", [])
    assert (mine.price, mine.store, mine.notes, mine.signed_by, mine.same_as) == (None, "", "", "", "")
    assert mine.cover and mine.cover != sams.cover
    assert robin.get(reverse("item", args=[mine.pk])).context["twins"] == [sams]


# ---- lists


def test_a_friends_copy_does_not_stand_in_for_yours(people, club, sams):
    robin, record = people["robin"], Record(title="The Hobbit", identifier=ISBN, owned=True, price=Decimal(3))
    made = bring_in(club, [("spreadsheet", record)], by=robin, owner=robin)
    assert [item.owner for item in made.added] == [robin]
    # The next time, it is there.
    again = bring_in(club, [("spreadsheet", record)], by=robin, owner=robin)
    assert (len(again.added), again.known) == (0, 1)


def test_what_someone_read_can_be_a_friends_copy(people, club, sams):
    robin = people["robin"]
    record = Record(title="The Hobbit", identifier=ISBN, status=Status.READ)
    assert not bring_in(club, [("goodreads", record)], by=robin, owner=robin).added
    assert Personal.objects.get(user=robin).item == sams


def test_a_managers_list_puts_no_price_on_someone_elses_copy(people, club):
    club.memberships.update(role="manager")
    theirs = Item.objects.create(collection=club, title="Emma")
    record = Record(title="Emma", maker="Jane Austen", status=Status.READ, price=Decimal(3), notes="Mine")
    assert not bring_in(club, [("goodreads", record)], by=people["robin"], owner=people["robin"]).added
    theirs.refresh_from_db()
    assert (theirs.maker, theirs.price, theirs.notes) == ("Jane Austen", None, "")


def test_syncing_adds_yours_beside_a_friends(people, shelf, sams, shelfie, link):  # noqa: F811
    link.synced.create(collection=sams.collection)
    shelfie.books = {"1": Record(title="The Hobbit", identifier=ISBN, source_id="1", owned=True, status=Status.READ)}
    syncing.sync(link)
    mine = shelf.items.get()
    assert Personal.objects.get(user=people["robin"]).item == mine
    syncing.sync(link)
    assert Item.objects.count() == 2


def test_syncing_that_adds_nothing_marks_a_friends_copy(people, shelf, sams, shelfie, link):  # noqa: F811
    link.synced.update(add="none")
    link.synced.create(collection=sams.collection)
    shelfie.books = {"1": Record(title="The Hobbit", identifier=ISBN, source_id="1", owned=True, status=Status.READ)}
    syncing.sync(link)
    assert not shelf.items.exists() and Personal.objects.get(user=people["robin"]).item == sams


def test_a_list_for_other_trackers_has_each_isbn_once(people, shelf, club, sams):
    robin = people["robin"]
    for more in ({"copies": 2}, {"signed": True}):
        Item.objects.create(collection=shelf, **HOBBIT, **more)
    Item.objects.create(collection=club, title="Emma")
    Personal.objects.create(item=sams, user=robin, status="read")
    [(_, content)] = as_goodreads(Export(robin, [club, shelf]), "x")
    rows = {row["Title"]: row for row in csv.DictReader(io.StringIO(content.decode()))}
    assert {title: row["Owned Copies"] for title, row in rows.items()} == {"The Hobbit": "3", "Emma": "0"}
    assert rows["The Hobbit"]["Exclusive Shelf"] == "read"


# ---- search


def test_finding_what_there_is_more_of(robin, people, shelf, club, sams):
    mine = Item.objects.create(collection=shelf, **HOBBIT)
    twice = Item.objects.create(collection=shelf, title="Dune", maker="Frank Herbert", copies=2)
    Item.objects.create(collection=shelf, title="Emma", maker="Jane Austen")
    url = reverse("search")
    assert set(robin.get(url, {"again": "own"}).context["page"]) == {twice}
    page = robin.get(url, {"again": "others"})
    assert set(page.context["page"]) == {mine, sams} and "Sam&#x27;s, in Book club" in page.text
    assert set(robin.get(url, {"again": "others", "whose": people["robin"].pk}).context["page"]) == {mine}
    assert "2 copies" in robin.get(url).text


def test_a_filter_with_one_choice_shows_when_it_splits_things(robin, shelf):
    Item.objects.create(collection=shelf, title="Dune", signed=True)
    keys = lambda: {f["facet"].key for f in robin.get(reverse("search")).context["facets"]}  # noqa: E731
    assert "signed" not in keys()
    Item.objects.create(collection=shelf, title="Emma")
    assert "signed" in keys() and "again" not in keys()


def test_many_of_the_same_thing_are_counted_quickly(people, shelf):
    items = [Item(pk=n, collection=shelf, title="Forest", maker="A", work_key="forest|a") for n in range(20000)]
    copies.mark(items)
    assert items[0].again and not items[0].elsewhere


# ---- one count again


@pytest.fixture
def pair(robin, people, shelf, book):
    """Two of three copies in one count, and one that was set apart from them."""
    book.copies, book.price, book.source, book.source_id = 3, Decimal("9.00"), "openlibrary", "OL1M"
    book.save()
    robin.post(reverse("item_apart", args=[book.pk]))
    book.refresh_from_db()
    return book, shelf.items.exclude(pk=book.pk).get()


def together(client, one, other):
    return client.post(reverse("item_join", args=[one.pk]), {"other": other.pk}, follow=True)


def test_copies_become_one_count_again(robin, people, shelf, pair, picture):
    book, apart = pair
    sam = people["sam"]
    covers.choose(book, covers.add(book, covers.read(picture()), by=people["robin"]))
    copies.copy_cover(apart, book)
    photo = covers.add(apart, covers.read(picture((9, 9, 200), (300, 500))), by=people["robin"], caption="A crease")
    book.save()
    apart.notes, apart.condition = "From the fair", "fine"
    apart.save()
    apart.tags.create(code="K2M4P6R8")
    keep(apart, SimpleUploadedFile("receipt.pdf", b"%PDF-1.4 "), by=people["robin"], what="receipt")
    put(favorites_of(people["robin"]), [apart.pk])
    Loan.objects.create(item=apart, borrower=sam)
    apart.personal.create(user=sam, rating=4, review="Sam's word")
    assert "Count it with this one" in robin.get(reverse("item", args=[book.pk])).text

    assert "That makes 3 copies" in together(robin, book, apart).text
    book = shelf.items.get()
    assert (book.copies, book.price, book.condition) == (3, Decimal("9.00"), "fine")
    assert book.notes.endswith("From the fair")
    assert [one.pk for one in book.pictures.exclude(name=book.cover)] == [photo.pk]  # the cover isn't there twice
    assert robin.get(reverse("item_cover", args=[book.pk, photo.name])).status_code == 200
    assert book.tags.get().code == "K2M4P6R8" and book.attachments.count() == book.loans.count() == 1
    assert book.list_entries.count() == 1 and book.personal.get().review == "Sam's word"


def test_what_differs_is_said_and_nothing_is_lost(robin, people, pair):
    book, apart = pair
    Item.objects.filter(pk=book.pk).update(condition="fine", place=Place.objects.create(user=people["robin"], name="A"))
    Item.objects.filter(pk=apart.pk).update(
        condition="worn", place=Place.objects.create(user=people["robin"], name="B"), value=5
    )
    said = together(robin, book, apart).text
    assert "Condition, Where it is, Worth now" in said
    book.refresh_from_db()
    assert book.copies == 2 and Item.objects.filter(pk=apart.pk).exists()


def test_only_copies_of_one_person_in_one_collection_become_one(client, people, shelf, pair, club, sams):
    book, apart = pair
    client.force_login(people["robin"])
    assert together(client, book, book).status_code == 404
    assert together(client, book, sams).status_code == 403
    Item.objects.filter(pk=apart.pk).update(owner=people["sam"])
    assert together(client, book, apart).status_code == 404
    Item.objects.filter(pk=apart.pk).update(owner=None, identifier="9780441013593")  # another edition
    assert together(client, book, apart).status_code == 404
    Item.objects.filter(pk=apart.pk).update(identifier=ISBN)
    inside = shelf.items.create(title="In it", box=apart)
    assert together(client, book, apart).status_code == 404
    inside.delete()
    # A manager who may not know where it is hears nothing of a place.
    Item.objects.filter(pk=apart.pk).update(place=Place.objects.create(user=people["robin"], name="Safe"))
    shelf.memberships.create(user=people["sam"], role="manager")
    client.force_login(people["sam"])
    assert together(client, book, apart).status_code == 404


def test_what_someone_said_about_both_is_kept(people, pair):
    book, apart = pair
    robin = people["robin"]
    book.personal.create(
        user=robin, status="read", rating=3, review="Fine", reads=[{"finished": "2020-01-01"}], times=1
    )
    apart.personal.create(user=robin, status="reading", review="Better", reads=[{"finished": "2024-01-01"}], times=1)
    assert copies.join(book, apart, by=robin) == []
    mine = book.personal.get()
    assert (mine.status, mine.rating, mine.review, mine.times) == ("reading", 3, "Fine\n\nBetter", 2)
    assert [read["finished"] for read in mine.reads] == ["2020-01-01", "2024-01-01"]


def test_a_service_does_not_bring_the_second_one_back(people, shelf, pair, shelfie, link):  # noqa: F811
    book, apart = pair
    for item, number in ((book, "7"), (apart, "8")):
        item.outside_ids.create(user=people["robin"], service="shelfie", remote_id=number)
    shelfie.has = [Record(title=book.title, maker=book.maker, identifier=ISBN, source_id=n, owned=True) for n in "78"]
    copies.join(book, apart, by=people["robin"])
    syncing.sync(link)
    link.refresh_from_db()
    assert not link.problem and shelf.items.count() == 1


def test_searching_asks_once_for_whose_things_are(robin, people, club):
    def asked():
        with CaptureQueriesContext(connection) as queries:
            assert robin.get(reverse("search"), {"q": "Owned"}).status_code == 200
        return len(queries)

    counts = []
    for number in range(2):
        for _ in range(3):
            club.items.create(title=f"Owned {number}", owner=people["robin"])
        asked()  # the first after a change also fills what is kept in memory
        counts.append(asked())
    assert counts[0] == counts[1]
