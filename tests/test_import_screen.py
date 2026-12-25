"""Bringing in a list: what someone sees before anything is saved, and what is kept then."""

import io
import zipfile
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from hoardstuff import lookup
from hoardstuff.importing import filling
from hoardstuff.importing.models import Unfilled, Upload, clear_uploads, folder
from hoardstuff.inventory.models import Collection, CollectionType, Item, Membership
from hoardstuff.tracking.models import OutsideId, Personal
from hoardstuff.wishes.models import Wish

from .test_importing import DVD_PROFILER, GOODREADS

WITH_REVIEW = GOODREADS.encode()


@pytest.fixture(autouse=True)
def _own_folder(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def robin(client, people):
    client.force_login(people["robin"])
    return client


@pytest.fixture
def films(people):
    return Collection.objects.create(
        owner=people["robin"], name="Films", type=CollectionType.objects.get(lookup="screen")
    )


def choose(client, shelf, *contents):
    files = [SimpleUploadedFile(f"list{n}.csv", content) for n, content in enumerate(contents)]
    answer = client.post(f"/collections/{shelf.pk}/import/", {"files": files})
    assert answer.status_code == 302
    return answer.url


def test_a_goodreads_list(robin, shelf, people):
    assert b"Goodreads" in robin.get(f"/collections/{shelf.pk}/import/").content
    page = choose(robin, shelf, WITH_REVIEW)
    seen = robin.get(page)
    assert "3 books from Goodreads" in seen.text and not shelf.items.exists()
    ticked = {row["key"]: row["ticked"] for row in seen.context["lists"]}
    assert ticked == {"read": True, "currently-reading": False, "to-read": False}
    assert [row["ticked"] for row in seen.context["rows"]] == [True, False, False]

    answer = robin.post(page, {"save": 1, "list": ["read", "currently-reading"], "look_up": "on"}, follow=True)
    assert "2 books added." in answer.text
    dune = shelf.items.get(title="Dune")
    assert (dune.maker, dune.identifier, dune.data["pages"], dune.notes) == (
        "Frank Herbert", "9780441013593", 658, "Lent to Sam",
    )  # fmt: skip
    assert "title" in dune.edited and [list(change.values) for change in dune.changes.all()] == [["made"]]
    mine = dune.personal.get()
    assert (mine.user, mine.status, mine.rating, mine.times) == (people["robin"], "read", Decimal(5), 2)
    assert mine.reads == [{"finished": "2024-03-09"}] and mine.review.startswith("Sand.")
    assert dune.outside_ids.get().remote_id == "44767458"
    assert Unfilled.objects.count() == 2 and not Upload.objects.exists() and not list(folder().iterdir())


def test_reading_is_not_owning(robin, shelf):
    """What someone read may be borrowed, so they tick what they have."""
    page = choose(robin, shelf, WITH_REVIEW.replace(b"Lent to Sam,2,1", b"Lent to Sam,2,0"))
    seen = robin.get(page)
    assert "not always what you own" in seen.text and not any(row["ticked"] for row in seen.context["rows"])
    assert "Tick something first." in robin.post(page, {"save": 1, "ticking": 1}, follow=True).text
    # Without JavaScript the button for a whole list loads the page again, and keeps what was ticked.
    seen = robin.post(page, {"tick": "read", "ticking": 1, "one": ["2"]})
    assert [row["ticked"] for row in seen.context["rows"]] == [True, False, True] and not shelf.items.exists()
    robin.post(page, {"save": 1, "ticking": 1, "one": ["0", "2", "99", "x"]})
    assert {item.title for item in shelf.items.all()} == {"Dune", "The Hobbit"}
    again = robin.get(choose(robin, shelf, WITH_REVIEW))
    assert [row["ticked"] for row in again.context["rows"]] == [True, False, True]  # those are here


def test_the_comics_in_a_goodreads_list(robin, people):
    comics = Collection.objects.create(
        owner=people["robin"], name="Comics", type=CollectionType.objects.get(slug="comics")
    )
    issue = b"3,Robin Hood #3,Someone,,,,,0,,,Paperback,,,2016,,,to-read,,to-read,,,,0,0\n"
    robin.post(choose(robin, comics, WITH_REVIEW + issue), {"save": 1, "ticking": 1, "one": ["3"]})
    comic = comics.items.get()
    assert (comic.title, comic.series, comic.series_number) == ("Robin Hood #3", "Robin Hood", "3")


def test_wishes_leave_out_what_was_ticked(robin, shelf):
    more = b"3,Emma,Jane Austen,,,,,0,,,Paperback,,,1815,,,to-read,,to-read,,,,0,0\n"
    page = choose(robin, shelf, WITH_REVIEW + more)
    assert [row["key"] for row in robin.get(page).context["wishable"]] == ["to-read"]
    robin.post(page, {"save": 1, "ticking": 1, "one": ["3"], "wish": "to-read", "wish_list": "Books"})
    assert [item.title for item in shelf.items.all()] == ["Emma"]
    assert [wish.title for wish in Wish.objects.all()] == ["The Hobbit"]


def test_the_same_list_again_adds_nothing(robin, shelf):
    for _ in range(2):
        page = choose(robin, shelf, WITH_REVIEW)
        robin.post(page, {"save": 1, "list": ["read", "currently-reading", "to-read"]})
    assert shelf.items.count() == 3 and Personal.objects.count() == 3 and OutsideId.objects.count() == 3


def test_what_is_there_keeps_its_own_details_and_gets_the_missing_ones(robin, shelf, people):
    mine = Item.objects.create(
        collection=shelf, title="Dune", identifier="9780441013593", data={"pages": 700}, added_by=people["robin"]
    )
    page = choose(robin, shelf, WITH_REVIEW)
    assert "1 is in" in robin.get(page).text
    answer = robin.post(page, {"save": 1, "list": ["read"]}, follow=True)
    assert "1 was here already, and 1 of those got something that was missing." in answer.text
    mine.refresh_from_db()
    assert (mine.data["pages"], mine.data["publisher"], mine.maker) == (700, "Ace", "Frank Herbert")
    assert mine.changes.count() == 1


def test_another_edition_or_a_second_copy_is_its_own_thing(robin, shelf, people):
    Item.objects.create(
        collection=shelf, title="Dune", maker="Frank Herbert", identifier="9780441172719", added_by=people["robin"]
    )
    robin.post(choose(robin, shelf, WITH_REVIEW), {"save": 1, "list": ["read"]})
    assert shelf.items.filter(title="Dune").count() == 2
    rows = b"Title,Author,ISBN\nEmma,Jane Austen,9780141439587\nEmma,Jane Austen,9780141439587\n"
    robin.post(choose(robin, shelf, rows), {"save": 1})
    assert shelf.items.filter(title="Emma").count() == 2


def test_only_what_is_marked_as_owned(robin, shelf):
    page = choose(robin, shelf, WITH_REVIEW)
    assert robin.get(page).context["marked"] == 1
    robin.post(page, {"save": 1, "marked": "on", "list": ["read", "currently-reading", "to-read"]})
    assert [item.title for item in shelf.items.all()] == ["Dune"]


def test_dvd_profiler(robin, films):
    robin.post(choose(robin, films, DVD_PROFILER.encode("cp1252")), {"save": 1, "list": ["Owned"]})
    film = films.items.get()
    assert (film.title, film.price, film.store, film.acquired_on) == (
        "Amélie", Decimal("9.99"), "Best Buy", date(2009, 4, 13),
    )  # fmt: skip


def test_a_file_for_another_kind_of_collection(robin, films):
    seen = robin.get(choose(robin, films, WITH_REVIEW))
    assert "is from Goodreads, which isn&#x27;t for a collection like this one" in seen.text
    assert b'name="save"' not in seen.content


def test_saying_what_the_columns_mean(robin, shelf):
    page = choose(robin, shelf, b"Naam,Schrijver,Kast\nMax Havelaar,Multatuli,Study > Shelf 2\n")
    seen = robin.get(page)
    assert "None of the columns looks like a title" in seen.text
    robin.post(page, {"columns": 1, "heading": ["Naam", "Schrijver", "Kast"], "is": ["title", "maker", "location"]})
    assert "Max Havelaar" in robin.get(page).text
    robin.post(page, {"save": 1})
    book = shelf.items.get()
    assert (book.title, book.maker, book.place.name, book.place.parent.name) == (
        "Max Havelaar", "Multatuli", "Shelf 2", "Study",
    )  # fmt: skip


@pytest.mark.parametrize("where", ["x" * 90, " > ".join("abcdefghijkl")])
def test_a_place_that_cannot_be_one_stays_a_place(robin, shelf, where):
    """People who may not know where a thing is can read its notes."""
    robin.post(choose(robin, shelf, f"Title,Location\nEmma,{where}\nEmil,{where}\n".encode()), {"save": 1})
    emma, emil = shelf.items.order_by("-title")
    assert emma.place == emil.place and emma.place.note == where and len(emma.place.name) <= 60
    assert emma.notes == ""


def test_several_ebooks_and_one_that_is_none(robin, shelf, picture):
    def epub(title):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as made:
            made.writestr("mimetype", "application/epub+zip")
            made.writestr(
                "META-INF/container.xml",
                '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                '<rootfile full-path="a.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
            )
            made.writestr(
                "a.opf",
                '<package xmlns="http://www.idpf.org/2007/opf" '
                'xmlns:dc="http://purl.org/dc/elements/1.1/" version="3.0"'
                ">"
                f'<metadata><dc:title>{title}</dc:title></metadata><manifest><item id="c" href="c.png" '
                'media-type="image/png" properties="cover-image"/></manifest></package>',
            )
            made.writestr("c.png", picture())
        return out.getvalue()

    page = choose(robin, shelf, epub("Emma"), epub("Persuasion"), b"%PDF-1.7 not a list")
    seen = robin.get(page)
    assert "2 books from" in seen.text and "list2.csv" in seen.text
    robin.post(page, {"save": 1})
    assert [bool(book.cover) for book in shelf.items.all()] == [True, True]
    assert {book.data["format"] for book in shelf.items.all()} == {"Ebook"}


def test_who_may(client, people, shelf):
    client.force_login(people["robin"])
    page = choose(client, shelf, WITH_REVIEW)
    client.force_login(people["sam"])
    assert client.get(page).status_code == client.get(f"/collections/{shelf.pk}/import/").status_code == 404
    share = shelf.memberships.create(user=people["sam"], role=Membership.Role.VIEWER)
    assert client.get(f"/collections/{shelf.pk}/import/").status_code == 403
    share.role = Membership.Role.MEMBER
    share.save()
    assert client.get(f"/collections/{shelf.pk}/import/").status_code == 200
    assert client.get(page).status_code == 404  # it is someone else's file


def test_a_member_does_not_change_what_belongs_to_someone_else(client, people, shelf):
    Item.objects.create(collection=shelf, title="Dune", identifier="9780441013593", added_by=people["robin"])
    shelf.memberships.create(user=people["sam"], role=Membership.Role.MEMBER)
    client.force_login(people["sam"])
    only_read = WITH_REVIEW.replace(b"Lent to Sam,2,1", b"Lent to Sam,2,0")
    client.post(choose(client, shelf, only_read), {"save": 1, "list": ["read"]})
    dune = shelf.items.get()
    assert dune.maker == "" and dune.personal.get().user == people["sam"]


def test_files_nobody_finished_with_go(robin, shelf):
    choose(robin, shelf, WITH_REVIEW)
    clear_uploads()
    assert Upload.objects.count() == 1
    Upload.objects.update(created_at=timezone.now() - timedelta(days=2))
    clear_uploads()
    assert not Upload.objects.exists() and not list(folder().iterdir())
    page = choose(robin, shelf, WITH_REVIEW)
    robin.post(page, {"stop": 1})
    assert not Upload.objects.exists() and not shelf.items.exists()


# ---- your side of a thing


def test_only_you_see_yours(client, people, book, shelf):
    shelf.memberships.create(user=people["sam"], role=Membership.Role.VIEWER)
    client.force_login(people["sam"])
    said = {"status": "reading", "pages_read": 155, "rating": "4.5", "review": "Cosy."}
    client.post(f"/items/{book.pk}/yours/", said)
    seen = client.get(f"/items/{book.pk}/").text
    assert "Reading, page 155 of 310 (50%)" in seen and "4.5 out of 5" in seen
    client.force_login(people["robin"])
    assert "Cosy." not in client.get(f"/items/{book.pk}/").text
    client.force_login(people["alex"])
    assert client.post(f"/items/{book.pk}/yours/", said).status_code == 404
    shelf.public_token = "open"
    shelf.save()
    client.logout()
    assert "You and this" not in client.get(f"/shared/open/{book.pk}/").text


def test_reading_it_again(robin, book):
    where = f"/items/{book.pk}/yours/"
    robin.post(where, {"status": "reading", "started": "2024-01-01"})
    robin.post(where, {"status": "reading", "started": "2024-01-01", "finished": "2024-02-01"})
    mine = Personal.objects.get()
    assert (mine.status, mine.times) == ("read", 1)
    robin.post(where, {"status": "reading", "started": "2025-01-01"})
    robin.post(where, {"status": "read", "started": "2025-01-01", "finished": "2025-01-09"})
    mine.refresh_from_db()
    assert [read["finished"] for read in mine.reads] == ["2024-02-01", "2025-01-09"] and mine.times == 2
    assert (
        "before you started" in robin.post(where, {"started": "2025-01-01", "finished": "2024-01-01"}, follow=True).text
    )


# ---- looking up the rest


def waiting(shelf, people, **values):
    item = Item.objects.create(collection=shelf, added_by=people["robin"], **values)
    Unfilled.objects.create(item=item, user=people["robin"])
    return item


def test_the_rest_is_looked_up(shelf, people, monkeypatch):
    item = waiting(shelf, people, title="Dune", identifier="9780441013593", edited=["title"])
    found = lookup.Candidate(
        "DUNE",
        "openlibrary",
        "OL1M",
        maker="Frank Herbert",
        identifier="9780441013593",
        data={"pages": 658},
        exact=True,
    )
    monkeypatch.setattr(lookup, "find", lambda *args, **kwargs: lookup.Result("", candidates=[found]))
    monkeypatch.setattr(lookup, "enrich", lambda one: one)
    filling.fill_in()
    item.refresh_from_db()
    assert (item.title, item.maker, item.data, item.source) == ("Dune", "Frank Herbert", {"pages": 658}, "openlibrary")
    assert not Unfilled.objects.exists()


def test_by_title_only_what_holds_for_every_edition(shelf, people, monkeypatch):
    item = waiting(shelf, people, title="Dune", maker="Frank Herbert")
    found = lookup.Candidate(
        "Dune", "openlibrary", "OL1M", maker="Frank Herbert", identifier="9780441013593",
        data={"pages": 658, "summary": "Sand."},
    )  # fmt: skip
    other = lookup.Candidate("Dune", "openlibrary", "OL2M", maker="Someone Else", data={"summary": "No."})
    monkeypatch.setattr(lookup, "find", lambda *args, **kwargs: lookup.Result("", candidates=[other, found]))
    monkeypatch.setattr(lookup, "enrich", lambda one: one)
    filling.fill_in()
    item.refresh_from_db()
    assert (item.data, item.identifier, item.source) == ({"summary": "Sand."}, "", "")


def test_one_thing_that_goes_wrong_does_not_stop_the_rest(shelf, people, monkeypatch):
    bad, good = (waiting(shelf, people, title=title, maker="Frank Herbert") for title in ("Dune", "Dune Messiah"))

    def find(kind, words, **_):
        if words.title == "Dune":
            raise TypeError("a plugin's mistake")
        found = lookup.Candidate(words.title, "openlibrary", "OL1M", maker=words.maker, data={"summary": "Sand."})
        return lookup.Result("", candidates=[found])

    monkeypatch.setattr(lookup, "find", find)
    monkeypatch.setattr(lookup, "enrich", lambda one: one)
    filling.fill_in()
    good.refresh_from_db()
    left = Unfilled.objects.get()
    assert good.data == {"summary": "Sand."} and (left.item, left.tries) == (bad, 1)


def test_a_source_that_is_down_is_asked_later(shelf, people):
    waiting(shelf, people, title="Dune", identifier="9780441013593")
    filling.fill_in()  # tests have no network
    left = Unfilled.objects.get()
    assert left.tries == 1 and left.not_before > timezone.now()
    Unfilled.objects.update(tries=4, not_before=timezone.now())
    filling.fill_in()
    left.refresh_from_db()
    assert left.given_up
    Unfilled.objects.update(not_before=timezone.now())
    filling.fill_in()  # it waits for someone now
    left.refresh_from_db()
    assert left.tries == 5
