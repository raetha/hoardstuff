"""Removing things: the bin, what was sold, given away or lost, and who sees that."""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from hoardstuff.accounts.models import User
from hoardstuff.importing import bringing_back
from hoardstuff.importing.saving import bring_in
from hoardstuff.inventory import covers, places, refresh, removing
from hoardstuff.inventory.models import Collection, CollectionType, Item, Place
from hoardstuff.lending.models import BorrowRequest, Loan
from hoardstuff.lists.keeping import favorites_of, put
from hoardstuff.plugins import Record
from hoardstuff.tracking import syncing

from .test_watching import DUNE, HEAT, films, heat, linked, on_trakt  # noqa: F401


@pytest.fixture(autouse=True)
def _files(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def robin(client, people):
    client.force_login(people["robin"])
    return client


def remove(client, item, why="bin", **said):
    return client.post(reverse("item_remove", args=[item.pk]), {"why": why, "count": 1, **said})


def binned(item, days=0, by=None):
    removing.put_in_bin(item, by=by)
    type(item).everything.filter(pk=item.pk).update(binned_at=timezone.now() - timedelta(days=days))
    return item


# ---- things


def test_a_mistake_waits_in_the_bin_and_comes_back(robin, people, book, shelf):
    put(favorites_of(people["robin"]), [book.pk])
    assert "Why" in robin.get(reverse("item_remove", args=[book.pk])).text
    assert remove(robin, book).url == reverse("collection", args=[shelf.pk])
    for page in (
        reverse("collection", args=[shelf.pk]),
        reverse("home"),
        "/search/?q=hobbit",
        "/lists/",
        "/statistics/",
    ):
        assert "The Hobbit" not in robin.get(page).text.replace("The Hobbit is in the bin", ""), page
    assert robin.get(reverse("item", args=[book.pk])).status_code == 404
    page = robin.get(reverse("bin")).text
    assert "The Hobbit" in page and "Removed by Robin" in page
    assert "The Hobbit" not in robin.get(reverse("let_go")).text

    assert robin.post(reverse("item_put_back", args=[book.pk])).url == reverse("item", args=[book.pk])
    assert "The Hobbit" in robin.get(reverse("collection", args=[shelf.pk])).text
    assert "The Hobbit" in robin.get("/lists/").text  # it's still a favorite


def test_the_bin_empties_itself(shelf, book, people, django_capture_on_commit_callbacks):
    picture = covers.add(book, Image.new("RGB", (400, 600)))
    fresh = Item.objects.create(collection=shelf, title="Dune")
    sold = Item.objects.create(collection=shelf, title="Emma")
    removing.let_go(sold, "sold", on=date(2001, 1, 1))
    binned(book, days=31), binned(fresh, days=29)
    with django_capture_on_commit_callbacks(execute=True):
        removing.empty_bin()
    assert {item.title for item in Item.everything.all()} == {"Dune", "Emma"}  # what was sold stays
    assert not default_storage.exists(covers.path(picture.name))


def test_sold_with_a_price(robin, people, book, shelf):
    book.price = 20
    book.save()
    remove(robin, book, "sold", on="2026-05-03", to="Sam at work", got="12.50")
    book = Item.everything.get(pk=book.pk)
    assert (book.gone, book.gone_on, book.gone_to, book.gone_for) == (
        "sold", date(2026, 5, 3), "Sam at work", Decimal("12.50"),
    )  # fmt: skip
    assert not shelf.items.exists()
    page = robin.get(reverse("let_go")).text
    assert "Sold to Sam at work on 3 May 2026 for $12.50" in page and "Paid $20.00" in page
    assert "brought in $12.50" in page

    # It can be put right, thrown away, and brought back as sold.
    remove(robin, book, "given", to="Sam", on="")
    assert "Given away to Sam" in robin.get(reverse("let_go")).text
    remove(robin, book)
    assert "marked as given away" in robin.get(reverse("bin")).text
    assert "The Hobbit" not in robin.get(reverse("let_go")).text
    robin.post(reverse("item_put_back", args=[book.pk]))
    assert "The Hobbit" in robin.get(reverse("let_go")).text and not shelf.items.exists()
    robin.post(reverse("item_put_back", args=[book.pk]))
    assert shelf.items.get() == book
    assert Item.objects.get().gone_to == ""


def test_nothing_is_sold_on_a_day_to_come(robin, book):
    assert "still to come" in remove(robin, book, "sold", on="2999-01-01").text
    assert Item.objects.exists()


def test_what_is_said_about_a_sale_is_not_thrown_in_the_bin(robin, book):
    assert "clear what you filled in" in remove(robin, book, "bin", got="5").text
    assert Item.objects.exists()


def test_one_of_several_copies(robin, book, shelf):
    book.copies, book.price = 3, 30
    book.save()
    assert "There are only 3" in remove(robin, book, "sold", count=4).text
    remove(robin, book, "sold", count=2, got=8)
    book.refresh_from_db()
    gone = Item.everything.exclude(gone="").get()
    assert (book.copies, book.price, gone.copies, gone.price) == (1, 10, 2, 20)
    book.copies = 2
    book.save()
    remove(robin, book, count=2)
    assert not shelf.items.exists() and Item.everything.count() == 2


def test_who_may(client, people, shelf, book):
    """Managers can put anyone's thing in the bin, but only its owner deletes it for good."""
    robin, alex, sam = people["robin"], people["alex"], people["sam"]
    shelf.memberships.create(user=alex, role="manager")
    shelf.memberships.create(user=sam, role="member")
    dune = Item.objects.create(collection=shelf, title="Dune", owner=robin, price=7)
    client.force_login(sam)
    assert remove(client, dune).status_code == 403
    removing.let_go(dune, "sold", got=3)
    binned(book)
    for name in ("bin", "let_go"):
        assert "Dune" not in client.get(reverse(name)).text and "The Hobbit" not in client.get(reverse(name)).text
    for item in (book, dune):
        for name in ("item_put_back", "item_delete"):
            assert client.post(reverse(name, args=[item.pk])).status_code == 404
        assert client.get(reverse("item_remove", args=[item.pk])).status_code == 404

    client.force_login(alex)
    page = client.get(reverse("let_go")).text
    assert "Dune" in page and "brought in" not in page  # it's not Alex's money
    page = client.get(reverse("bin")).text
    assert "The Hobbit" in page and "Delete for good" not in page
    assert client.post(reverse("item_delete", args=[book.pk])).status_code == 403
    client.force_login(robin)
    assert client.post(reverse("item_delete", args=[dune.pk])).status_code == 403  # not in the bin
    client.post(reverse("item_delete", args=[book.pk]))
    assert list(Item.everything.all()) == [dune]


def test_strangers_see_none_of_it(client, people, shelf, book):
    covers.show(book, covers.add(book, Image.new("RGB", (400, 600))))
    book.save()
    shelf.public_token = "t" * 32
    shelf.save()
    addresses = [
        reverse("public_item", args=["t" * 32, book.pk]),
        reverse("public_cover", args=["t" * 32, book.pk, book.cover]),
    ]
    assert [client.get(address).status_code for address in addresses] == [200, 200]
    for take_away in (lambda: binned(book), lambda: (removing.put_back(book), removing.let_go(book, "sold"))):
        take_away()
        assert [client.get(address).status_code for address in addresses] == [404, 404]
        client.force_login(people["sam"])
        assert client.get(reverse("item_cover", args=[book.pk, book.cover])).status_code == 404
        client.force_login(people["robin"])
        assert client.get(reverse("item_cover", args=[book.pk, book.cover])).status_code == 200
        client.logout()


def test_a_place_that_goes_takes_nothing_along(people, book):
    book.place = places.from_text("Study > Shelf 2", people["robin"])
    book.save()
    binned(book)
    places.take_away(Place.objects.get(name="Shelf 2"))
    assert Item.everything.get().place.name == "Study"


def test_a_removed_thing_is_not_on_the_loans_page(client, people, shelf, book):
    robin, sam = people["robin"], people["sam"]
    shelf.memberships.create(user=sam, role="viewer")
    dune = Item.objects.create(collection=shelf, title="Dune")
    Loan.objects.create(item=book, borrower=sam)
    Loan.objects.create(item=dune, name="A neighbour", returned_on=date(2026, 1, 2), lent_on=date(2026, 1, 1))
    BorrowRequest.objects.create(item=dune, user=sam)

    def page(person, name="loans"):
        client.force_login(person)
        return client.get(reverse(name)).text

    assert "The Hobbit" in page(robin) and "Dune" in page(robin) and "Dune" in page(robin, "loans_past")
    binned(book), removing.let_go(dune, "sold")
    assert not any(title in page(robin, name) for title in ("The Hobbit", "Dune") for name in ("loans", "loans_past"))
    assert "Dune" not in page(sam)
    assert "The Hobbit" in page(sam)  # who still has it at home
    assert reverse("item", args=[book.pk]) not in page(sam)
    removing.put_back(book), removing.put_back(dune)
    assert "The Hobbit" in page(robin) and "Dune" in page(robin)
    removing.let_go(book, "lost")
    assert "The Hobbit" not in page(sam)


# ---- collections


def test_a_collection_waits_in_the_bin(client, people, shelf, book):
    sam = people["sam"]
    shelf.memberships.create(user=sam, role="manager")
    shelf.public_token = "t" * 32
    shelf.save()
    client.force_login(people["robin"])
    client.post(reverse("collection_delete", args=[shelf.pk]), {"confirm": shelf.name})
    assert client.get(reverse("collection", args=[shelf.pk])).status_code == 404
    assert client.get(reverse("public", args=["t" * 32])).status_code == 404
    assert client.get(reverse("item", args=[book.pk])).status_code == 404
    assert "The Hobbit" not in client.get("/search/?q=hobbit").text
    assert "Robin&#x27;s books" in client.get(reverse("bin")).text
    Item.objects.update(source="openlibrary", source_id="1", checked_at=timezone.now() - timedelta(days=99))
    refresh.refresh_details()  # leaves it alone

    client.force_login(sam)
    assert "Robin&#x27;s books" not in client.get(reverse("bin")).text
    for name in ("collection_put_back", "collection_erase"):
        assert client.post(reverse(name, args=[shelf.pk])).status_code == 404

    client.force_login(people["robin"])
    client.post(reverse("collection_put_back", args=[shelf.pk]))
    assert client.get(reverse("item", args=[book.pk])).status_code == 200
    client.force_login(sam)
    assert client.get(reverse("item", args=[book.pk])).status_code == 200  # shared as it was


def test_a_binned_collection_goes_with_everything_in_it(robin, people, shelf, book):
    Item.objects.create(collection=shelf, title="Emma", gone="sold")
    binned(Item.objects.create(collection=shelf, title="Dune"))
    binned(shelf, days=31)
    removing.empty_bin()
    assert not Collection.everything.exists() and not Item.everything.exists()


def test_a_type_that_a_binned_collection_needs_stays(robin, people):
    kind = CollectionType.objects.create(slug="kits", name="Kits", noun="kit", created_by=people["robin"])
    binned(Collection.objects.create(owner=people["robin"], name="Kits", type=kind))
    robin.post(reverse("type_delete", args=[kind.pk]))
    assert CollectionType.objects.filter(pk=kind.pk).exists()


# ---- deleting an account


def _leave(client, person, **answers):
    client.force_login(person)
    return client.post(reverse("account_delete"), {"confirm": person.username, **answers})


def test_an_account_takes_along_what_it_removed(client, people, shelf, book, django_capture_on_commit_callbacks):
    robin, sam = people["robin"], people["sam"]
    kept = [covers.add(book, Image.new("RGB", (400, 600)))]
    binned(book, by=robin)
    Item.objects.create(collection=shelf, title="Emma", gone="sold", gone_to="A neighbour")
    other = Collection.objects.create(owner=robin, name="Attic", type=shelf.type)
    kept.append(covers.add(Item.objects.create(collection=other, title="Dune"), Image.new("RGB", (400, 600))))
    binned(other)
    theirs = Collection.objects.create(owner=sam, name="Club", type=shelf.type)
    theirs.memberships.create(user=robin, role="member")
    binned(Item.objects.create(collection=theirs, title="Circe", owner=robin))
    Item.objects.create(collection=theirs, title="Kindred", owner=robin, gone="given")
    stays = binned(Item.objects.create(collection=theirs, title="Rebecca", owner=sam), by=robin)
    client.force_login(robin)
    assert "2 books that you removed in <strong>Club</strong>" in client.get(reverse("account_delete")).text
    with django_capture_on_commit_callbacks(execute=True):
        _leave(client, robin)
    assert not User.objects.filter(pk=robin.pk).exists()
    assert list(Item.everything.all()) == [stays] and list(Collection.everything.all()) == [theirs]
    assert Item.everything.get().binned_by is None
    assert not any(default_storage.exists(covers.path(picture.name)) for picture in kept)


def test_what_others_have_in_the_bin_outlives_an_account(client, people, shelf, book):
    sam = people["sam"]
    shelf.memberships.create(user=sam, role="member")
    dune = binned(Item.objects.create(collection=shelf, title="Dune", owner=sam))
    binned(shelf)
    _leave(client, people["robin"])
    assert list(Item.everything.all()) == [dune]
    assert Collection.everything.get().owner == sam
    client.force_login(sam)
    client.post(reverse("collection_put_back", args=[shelf.pk]))
    client.post(reverse("item_put_back", args=[dune.pk]))
    assert client.get(reverse("item", args=[dune.pk])).status_code == 200


def test_an_heir_gets_what_is_there_and_not_what_was_sold(client, people, family):
    sam, alex = people["sam"], people["alex"]
    made = Collection.objects.create(owner=sam, name="Books", type=CollectionType.objects.get(slug="books"))
    made.memberships.create(group=family, role="member")
    here = Item.objects.create(collection=made, title="Dune")
    Item.objects.create(collection=made, title="Emma", gone="sold")
    binned(Item.objects.create(collection=made, title="Circe"))
    client.force_login(sam)
    page = client.get(reverse("account_delete")).text
    assert "What you removed, sold, gave away or lost" in page and "with my 1 book" in page
    _leave(client, sam, **{f"things-{made.pk}": str(alex.pk)})
    assert list(Item.everything.all()) == [here] and here.collection.items.get().owner == alex


# ---- lists from elsewhere


def test_a_list_does_not_bring_back_what_was_sold(robin, people, shelf, book):
    removing.let_go(book, "sold")
    listed = [("goodreads", Record(title="The Hobbit", maker="J.R.R. Tolkien", owned=True))]
    outcome = bring_in(shelf, listed, by=people["robin"])
    assert (outcome.gone, outcome.added) == (1, [])
    removing.put_in_bin(book, by=None)  # one in the bin may well be there to start over
    assert len(bring_in(shelf, listed, by=people["robin"]).added) == 1


@pytest.mark.parametrize("sold", [True, False])
def test_syncing_does_not_bring_back_what_was_removed(on_trakt, heat, people, sold):  # noqa: F811
    link = linked("trakt", people["robin"])
    link.synced.update(add="owned")
    syncing.sync(link)
    if sold:
        removing.let_go(heat, "sold")
    else:
        binned(heat, days=31)
    on_trakt["collection"].append({"movie": DUNE})
    syncing.sync(link)
    removing.empty_bin()
    syncing.sync(link)
    assert not link.problem
    assert [item.title for item in Item.objects.all()] == ["Dune"]


# ---- export


def test_export_has_what_was_sold_only_when_asked(client, people, shelf, book, settings, tmp_path, monkeypatch):
    shelf.memberships.create(user=people["sam"], role="viewer")
    Item.objects.create(
        collection=shelf, title="Emma", gone="sold", gone_on=date(2026, 5, 3), gone_to="A neighbour", gone_for=4
    )
    binned(Item.objects.create(collection=shelf, title="Dune"))

    def titles(person, **more):
        client.force_login(person)
        answer = client.get(reverse("export_file"), {"collection": shelf.pk, "format": "json", **more})
        return answer.content, {
            thing["title"] for c in json.loads(answer.content)["collections"] for thing in c["items"]
        }

    assert titles(people["robin"])[1] == {"The Hobbit"}
    assert titles(people["sam"], let_go=1)[1] == {"The Hobbit"}
    content, found = titles(people["robin"], let_go=1)
    assert found == {"The Hobbit", "Emma"}
    client.force_login(people["robin"])
    sheet = client.get(reverse("export_file"), {"collection": shelf.pk, "format": "csv", "let_go": 1}).text
    assert "Got for it" in sheet and "2026-05-03,A neighbour,4.0" in sheet

    # And back in.
    other = Collection.objects.create(owner=people["robin"], name="New", type=shelf.type)
    sent = client.post(reverse("import", args=[other.pk]), {"files": SimpleUploadedFile("a.json", content)})
    monkeypatch.setattr(bringing_back, "begin", lambda waiting: bringing_back.run(waiting.pk))
    client.post(sent.url, {"save": "1", "into-0": other.pk})
    emma = Item.everything.get(collection=other, title="Emma")
    assert (emma.gone, emma.gone_on, emma.gone_to, emma.gone_for) == ("sold", date(2026, 5, 3), "A neighbour", 4)
    assert [item.title for item in other.items.all()] == ["The Hobbit"]
