"""Asking the sources through the API, adding what they found, and copies and box sets."""

import pytest

from hoardstuff import siteconfig
from hoardstuff.inventory import places
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.wishes.models import WishList

from .test_api import Program
from .test_boxes import SHOW
from .test_card_pictures import binder, drawn, sources  # noqa: F401
from .test_lookup import ISBN, OPEN_LIBRARY, SHOP, TMDB_MOVIE, TMDB_SEARCH, UPC

pytestmark = pytest.mark.django_db


@pytest.fixture
def program(people):
    return Program(people["robin"], changes=True)


@pytest.fixture
def sams(people):
    return Program(people["sam"], changes=True)


@pytest.fixture
def dune(web):
    web.answers["openlibrary.org"] = OPEN_LIBRARY


@pytest.fixture
def films(web, people):
    siteconfig.save("tmdb_key", "short-key")
    web.answers |= {"upcitemdb.com": SHOP, "search/multi": TMDB_SEARCH, "movie/949": TMDB_MOVIE}
    return Collection.objects.create(owner=people["robin"], name="Films", type=CollectionType.objects.get(slug="dvds"))


def test_a_book_by_its_isbn(program, shelf, dune, people):
    answer = program.get(f"lookup?collection={shelf.pk}&q={ISBN}")
    (found,) = answer["found"]
    assert answer["certain"] and found["exact"] and found["owned"] is None
    assert (found["title"], found["type"], found["source"]["key"]) == ("Dune", "books", "openlibrary")
    shed = places.from_text("Shed", people["robin"])
    sent = {"found": found["found"], "copies": 2, "place": shed.pk, "owner": people["robin"].pk}
    done = program.send("POST", f"collections/{shelf.pk}/items/from-lookup", sent, status=201)
    item = Item.objects.get(pk=done["item"]["id"])
    assert (item.title, item.copies, item.place, item.owner) == ("Dune", 2, shed, people["robin"])
    assert program.get(f"lookup?collection={shelf.pk}&q={ISBN}")["found"][0]["owned"] == item.pk
    program.send("POST", f"changes/{done['change']}/undo")
    assert not shelf.items.exists()


def test_what_a_lookup_refuses(program, sams, shelf, dune, people):
    for asked in ("", f"?q={ISBN}", f"?collection={shelf.pk}&type=books&q=x", "?type=books", "?type=books&page=x"):
        assert program.get(f"lookup{asked}", status=400)["fields"], asked
    program.get("lookup?type=nothing&q=x", status=404)
    sams.get(f"lookup?collection={shelf.pk}&q={ISBN}", status=404)
    found = program.get(f"lookup?type=books&q={ISBN}")["found"][0]["found"]
    at = f"collections/{shelf.pk}/items/from-lookup"
    for sent, part in (
        ({"found": found[:-2]}, "found"),
        ({"found": found, "finish": "Foil"}, "finish"),
        ({"found": found, "copies": 0}, "copies"),
        ({"found": found, "seasons": ["1"]}, "seasons"),
        ({"found": found, "place": 999}, "place"),
        ({"found": found, "owner": people["sam"].pk}, "owner"),
    ):
        assert list(program.send("POST", at, sent, status=422)["fields"]) == [part]
    sams.send("POST", at, {"found": found}, status=404)
    Program(people["robin"]).send("POST", at, {"found": found}, status=403)
    assert not shelf.items.exists()


def test_a_type_without_sources_says_so(program):
    by_hand = next(kind for kind in CollectionType.objects.all() if kind.by_hand)
    assert program.get(f"lookup?type={by_hand.slug}&q=x", status=400)["code"] == "no_source"


def test_the_same_request_twice_adds_once(program, shelf, dune):
    found = program.get(f"lookup?type=books&q={ISBN}")["found"][0]["found"]
    at, key = f"collections/{shelf.pk}/items/from-lookup", {"Idempotency-Key": "a-1"}
    for _ in range(2):
        program.send("POST", at, {"found": found}, status=201, **key)
    assert shelf.items.get().copies == 1


def test_a_barcode_of_anything(program, shelf, films):
    answer = program.get(f"lookup/barcode?code={UPC}")
    (kind,) = answer["kinds"]
    assert kind["certain"] and kind["collections"] == [films.pk]
    assert (kind["found"][0]["title"], kind["found"][0]["type"]) == ("Heat", "dvds")
    sent = {"found": kind["found"][0]["found"]}
    done = program.send("POST", f"collections/{films.pk}/items/from-lookup", sent, status=201)
    assert program.get(f"lookup/barcode?code={UPC}")["yours"] == [done["item"]["id"]]
    assert program.get("lookup/barcode?code=12", status=400)["fields"]


def test_the_seasons_of_a_series(program, films, web):
    web.answers |= {"tv/1438": SHOW, "search/multi": {"results": [
        {"id": 1438, "media_type": "tv", "name": "The Wire", "first_air_date": "2002-06-02"}]}}  # fmt: skip
    (found,) = program.get(f"lookup?collection={films.pk}&q=wire")["found"]
    assert found["is_series"]
    answer = program.get(f"lookup?collection={films.pk}&editions_of={found['found']}")
    assert [one["number"] for one in answer["seasons"]] == ["0", "1", "2", "3"]
    sent = {"found": found["found"], "seasons": ["1", "2"]}
    done = program.send("POST", f"collections/{films.pk}/items/from-lookup", sent, status=201)
    assert films.items.get(pk=done["item"]["id"]).data["seasons"] == ["1", "2"]


def test_a_wish_that_was_looked_up(program, sams, people, dune):
    wishes = WishList.objects.create(owner=people["robin"], name="Birthday")
    found = program.get(f"lookup?type=books&q={ISBN}")["found"][0]["found"]
    at = f"wish-lists/{wishes.pk}/wishes/from-lookup"
    wish = program.send("POST", at, {"found": found, "type": "books"}, status=201)["wish"]
    assert wish["title"] == "Dune" and wishes.wishes.get().type.slug == "books"
    assert list(program.send("POST", at, {"found": found, "type": "x"}, status=422)["fields"]) == ["type"]
    sams.send("POST", at, {"found": found}, status=404)


# ---- copies


def test_copies_are_counted_set_apart_and_joined(program, sams, book):
    at = f"items/{book.pk}"
    assert program.send("POST", f"{at}/copies", {"copies": 2})["item"]["copies"] == 3
    one = program.send("POST", f"{at}/apart", status=201)["item"]
    assert one["id"] != book.pk and one["copies"] == 1
    program.send("PATCH", at, {"condition": "good"})
    program.send("PATCH", f"items/{one['id']}", {"condition": "worn"})
    assert "differ" in program.send("POST", f"{at}/join", {"other": one["id"]}, status=422)["detail"]
    program.send("PATCH", f"items/{one['id']}", {"condition": "good"})
    done = program.send("POST", f"{at}/join", {"other": one["id"]})
    assert done["item"]["copies"] == 3
    program.get(f"items/{one['id']}", status=404)
    program.send("POST", f"changes/{done['change']}/undo")
    assert program.get(at)["copies"] == 2 and program.get(f"items/{one['id']}")["copies"] == 1
    program.send("POST", f"{at}/join", {"other": book.pk}, status=404)
    assert program.send("POST", f"{at}/copies", {"copies": 0}, status=422)["fields"]
    sams.send("POST", f"{at}/copies", {"copies": 1}, status=404)


def test_one_copy_cannot_be_set_apart(program, book):
    assert program.send("POST", f"items/{book.pk}/apart", status=422)["detail"] == "There is only one copy."


def test_some_copies_go_elsewhere(program, sams, people):
    shelf = Collection.objects.create(
        owner=people["robin"], name="Binder", type=CollectionType.objects.get(slug="card-games")
    )
    card = Item.objects.create(
        collection=shelf, title="Forest", maker="Magic: The Gathering", source="scryfall", source_id="aaaa-1", copies=4
    )
    tin = places.from_text("Tin", people["robin"])
    found = program.send("POST", f"items/{card.pk}/spread", {"copies": 3, "place": tin.pk})["item"]
    assert found["copies"] == 3 and Item.objects.get(pk=found["id"]).place == tin
    card.refresh_from_db()
    assert card.copies == 1 and card.place is None
    program.send("POST", f"items/{card.pk}/spread", {"copies": 1, "place": 999}, status=404)
    sams.send("POST", f"items/{card.pk}/spread", {"copies": 1, "place": tin.pk}, status=404)


# ---- box sets


def test_a_box_is_filled_and_emptied(program, sams, shelf, book):
    box = Item.objects.create(collection=shelf, title="The box")
    found = program.send("POST", f"items/{box.pk}/contents", {"items": [book.pk]})["item"]
    assert found["contents"] == [book.pk]
    assert program.get(f"items/{book.pk}")["box"]["id"] == box.pk
    sams.send("DELETE", f"items/{book.pk}/box", status=404)
    program.send("DELETE", f"items/{book.pk}/box")
    assert program.get(f"items/{box.pk}")["contents"] == []


def test_adding_straight_into_a_box(program, shelf, dune, people):
    box = Item.objects.create(collection=shelf, title="The box")
    found = program.get(f"lookup?type=books&q={ISBN}")["found"][0]["found"]
    at = f"collections/{shelf.pk}/items/from-lookup"
    done = program.send("POST", at, {"found": found, "box": box.pk}, status=201)
    assert done["item"]["box"]["id"] == box.pk
    other = Collection.objects.create(owner=people["robin"], name="Other", type=shelf.type)
    at = f"collections/{other.pk}/items/from-lookup"
    program.send("POST", at, {"found": found, "box": box.pk}, status=404)
