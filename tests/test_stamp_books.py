"""Stamp books: which stamp goes in which place, and that they stand on their own, apart from coin books."""

from importlib import import_module
from urllib.parse import parse_qsl, urlsplit

import pytest
from django.apps import apps
from django.db import connection
from django.urls import reverse

from hoardstuff.bundles import keeping as bundles
from hoardstuff.bundles.kinds import named
from hoardstuff.bundles.models import Bundle
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.plugins import running
from hoardstuff.plugins.features import Told

running.loaded()
facts, places = (import_module(f"hoardstuff_plugin_stamp_books.{name}") for name in ("facts", "places"))
BOOK = named("stamp-books", "book")


def address(shelf, rest: str) -> str:
    return reverse("plugin_page", args=[shelf.pk, "stamp-books", rest])


@pytest.fixture
def stamps(people):
    return Collection.objects.create(
        owner=people["robin"], name="Stamps", type=CollectionType.objects.get(slug="stamps")
    )


@pytest.fixture
def coins(people):
    return Collection.objects.create(owner=people["robin"], name="Coins", type=CollectionType.objects.get(slug="coins"))


def where(book: dict, title="", maker="", year=None, **data) -> list[str] | None:
    """The labels of its places. None when it may belong there but doesn't say enough."""
    design = places.Design(places.read(book["lines"]), book.get("maker", ""), book.get("face_value", ""))
    found, unsure = design.places_of(facts.facts_of(Told(title, maker, year, "", data)))
    return None if unsure else [design.slots[at].label for at in found]


def test_what_the_lines_give():
    found = places.read("1-3\n12a Penny Black\n\n? 1840 Inverted\n3\nAirmail")
    assert [slot.number for slot in found] == ["1", "2", "3", "12a", "", ""]
    assert [slot.label for slot in found if slot.beside] == ["Inverted"]
    assert len(places.read("1-9999\n20000-29999")) == places.MOST


def test_a_place_is_known_by_what_was_stored_for_it():
    """People have these in what they left out, from when the books of coins and stamps were one plugin."""
    assert [slot.key for slot in places.read("7\n1840 Penny Black")] == ["||||||7", "1840|||pennyblack|||"]


def test_each_stamp_goes_in_its_own_place():
    book = {"lines": "1-3\n1840 Penny Black\n1840 Twopenny Blue", "maker": "United Kingdom"}
    assert where(book, "Penny Red", "UK", catalogue_number="Michel 3") == ["3"]
    assert where(book, "Penny Black", "Great Britain", 1840) == ["Penny Black"]
    assert where(book, "The blue one", "UK") == []
    assert where(book, "Blue, used", "UK", 1840) == ["Twopenny Blue"]
    assert where(book, "Penny Black", "France", 1840) == [] == where(book, "Something else", "UK", 1840)
    assert where(book, "Penny Black", year=1840) is None  # of which country?
    cents = {"lines": "1926 Liberty Bell", "face_value": "2 cents"}
    assert where(cents, "Liberty Bell", year=1926, face_value="2¢") == ["Liberty Bell"]
    assert where(cents, "Liberty Bell", year=1926, face_value="5c") == []


def test_a_book_from_start_to_end(robin, stamps):
    form = {"name": "Early ones", "maker": "United Kingdom", "lines": "1-3\n1840 Penny Black"}
    started = robin.get(address(stamps, "new/"))
    assert "coin" not in started.text.split("<main")[1] and "required." not in started.text
    made = robin.post(address(stamps, "new/"), form)
    Item.objects.create(collection=stamps, title="Penny Red", maker="UK", data={"catalogue_number": "Michel 3"})
    Item.objects.create(collection=stamps, title="Penny Black", maker="UK", year=1840)
    page = robin.get(made.url)
    laid = page.context["laid"]
    assert [spot.title for spot in laid.of("here")] == ["3", "Penny Black"] and laid.missing == 2
    new = dict(parse_qsl(urlsplit(laid.of("missing")[0].add).query))
    assert new["title"] == "Early ones 1" and new["data.catalogue_number"] == "1"
    assert "2 of 4, 2 missing" in robin.get(f"/collections/{stamps.pk}/?view=books").text

    book = Bundle.objects.get()
    robin.post(address(stamps, f"{book.pk}/count/"), {"leave": "||||||1"})
    assert robin.get(made.url).context["laid"].total == 3
    assert "Count it again" in robin.get(f"{made.url}?show=missing").text
    edit = address(stamps, f"{book.pk}/edit/")
    opened = robin.get(edit).text
    assert "Penny Black</textarea>" in opened and "required." not in opened
    assert robin.post(edit, form | {"lines": " "}).status_code == 200
    robin.post(edit, form | {"lines": "3"})
    assert robin.get(made.url).context["laid"].total == 1
    robin.post(address(stamps, f"{book.pk}/delete/"))
    assert not Bundle.objects.exists() and stamps.items.count() == 2


def test_who_may_do_what(client, stamps, people):
    book = bundles.start(BOOK, stamps, "Early ones", {"lines": "1-3"})
    client.force_login(people["sam"])
    page = address(stamps, f"{book.pk}/")
    assert client.get(page).status_code == 404
    stamps.memberships.create(user=people["sam"], role="viewer")
    seen = client.get(page)
    assert seen.status_code == 200 and "Add it" not in seen.text
    assert client.post(f"{page}count/", {"leave": "||||||1"}).status_code == 403
    for rest in ("new/", f"{book.pk}/edit/", f"{book.pk}/delete/"):
        assert client.post(address(stamps, rest)).status_code == 403


@pytest.mark.parametrize("gone", ["coin-books", "stamp-books"])
def test_either_works_without_the_other(robin, coins, stamps, monkeypatch, gone):
    left = {name: plugin for name, plugin in running.loaded().items() if name != gone}
    monkeypatch.setattr(running, "loaded", lambda: left)
    for shelf, plugin in ((coins, "coin-books"), (stamps, "stamp-books")):
        page = robin.get(f"/collections/{shelf.pk}/?view=books")
        assert (page.context["view"] == "books") == (plugin != gone)
        there = robin.get(reverse("plugin_page", args=[shelf.pk, plugin, "new/"]))
        assert there.status_code == (404 if plugin == gone else 200)


def test_books_from_when_it_was_one_plugin_move_along(robin, coins, stamps):
    says = {"lines": "1-3", "left_out": ["||||||1"]}
    old = Bundle.objects.create(collection=stamps, plugin="coin-books", kind="book", name="Early ones", data=says)
    cents = Bundle.objects.create(collection=coins, plugin="coin-books", kind="book", name="Cents", data=says)
    deck = Bundle.objects.create(collection=stamps, plugin="decks", kind="deck", name="Odd")
    import_module("hoardstuff.bundles.migrations.0003_stamp_books").split(apps, connection.schema_editor())
    now = dict(Bundle.objects.values_list("pk", "plugin"))
    assert now == {old.pk: "stamp-books", cents.pk: "coin-books", deck.pk: "decks"}
    laid = robin.get(address(stamps, f"{old.pk}/")).context["laid"]
    assert laid.total == 2 and [spot.title for spot in laid.of("left")] == ["1"]
