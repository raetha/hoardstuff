"""Scanning anything: which collection it goes in, and when someone is asked."""

import pytest
from django.urls import reverse

from hoardstuff import lookup, siteconfig
from hoardstuff.inventory.models import Collection, CollectionType, Item, Place
from hoardstuff.lookup import everywhere

from .test_card_pictures import binder, drawn, fingerprint, listed, sources  # noqa: F401
from .test_lego_and_cards import SETS, lego  # noqa: F401
from .test_lookup import ISBN, MUSICBRAINZ, OPEN_LIBRARY, SHOP, TMDB_MOVIE, TMDB_SEARCH, UPC

PAGE = "/scan/add/"


@pytest.fixture
def make(people):
    def collection(name, slug, owner="robin"):
        return Collection.objects.create(owner=people[owner], name=name, type=CollectionType.objects.get(slug=slug))

    return collection


@pytest.fixture
def films(web, make):
    siteconfig.save("tmdb_key", "short-key")
    web.answers |= {"upcitemdb.com": SHOP, "search/multi": TMDB_SEARCH, "movie/949": TMDB_MOVIE}
    return make("Films", "dvds")


def scan(client, code=UPC, **more):
    return client.post(PAGE, {"q": code, **more}, headers={"X-Fragment": "1"})


def asked(page):
    return page.context["answer"]


# ---- what a shop's words say


@pytest.mark.parametrize(
    ("title", "category", "kinds"),
    [
        ("Heat (Blu-ray + Digital) [1995]", "", ["screen"]),
        ("Heat", "Media > DVDs & Videos", ["screen"]),
        ("LEGO Star Wars Millennium Falcon 75192", "Toys & Games > Toys > Building Toys", ["lego"]),
        ("LEGO Star Wars: The Skywalker Saga - PlayStation 4", "Software > Video Game Software", ["videogames"]),
        ("Catan Board Game", "Toys & Games > Games > Board Games", ["boardgames"]),
        ("Homogenic", "Media > Music & Sound Recordings", ["music"]),
        ("A diamond ring", "Apparel & Accessories > Jewelry > Rings", ["jewelry"]),
        ("Discovery of LPG", "", []),
        ("A toaster", "Home & Garden > Kitchen Appliances", []),
    ],
)
def test_what_shops_say_tells_the_kind(title, category, kinds):
    assert lookup.sold_as(title, category) == kinds


def test_when_a_shop_contradicts_itself_both_count():
    assert set(lookup.sold_as("Jaws DVD", "Toys & Games > Games > Board Games")) == {"screen", "boardgames"}


# ---- one answer to everything


def test_each_thing_goes_in_the_collection_of_its_type(robin, web, shelf, films, make):
    records = make("Records", "music")
    web.answers["openlibrary.org"] = OPEN_LIBRARY
    assert "Dune is in Robin&#x27;s books now." in scan(robin, ISBN).text
    assert "Heat is in Films now." in scan(robin).text
    film = films.items.get()
    assert (film.title, film.identifier, film.data["format"], film.owner) == ("Heat", UPC, "Blu-ray", None)
    web.answers["ws/2/release"] = MUSICBRAINZ
    Item.objects.filter(pk=film.pk).update(identifier="")
    page = scan(robin, "724384260958")
    assert "Homogenic is in Records now." in page.text
    assert [one["item"].title for one in page.context["log"]] == ["Homogenic", "Heat", "Dune"]
    assert records.items.count() == shelf.items.count() == 1


def test_a_source_that_knows_the_barcode_spares_the_shop(robin, web, films, make):
    make("Records", "music")
    web.answers["ws/2/release"] = MUSICBRAINZ
    scan(robin)
    assert not any("upcitemdb" in address for address, _ in web.asked)


def test_a_lego_set_is_known_by_the_number_in_its_name(robin, lego, make):  # noqa: F811
    siteconfig.save("rebrickable_key", "key")
    sets = make("Bricks", "lego")
    lego.answers["upcitemdb.com"] = {"items": [{"ean": "0" + UPC, "title": "LEGO Star Wars Millennium Falcon 75192"}]}
    assert "is in Bricks now" in scan(robin).text
    assert sets.items.get().data["set_number"] == "75192-1"


def test_in_a_shared_collection_it_is_the_one_who_scans_whose_it_is(client, people, films):
    films.memberships.create(user=people["sam"], role="member")
    client.force_login(people["sam"])
    scan(client)
    assert films.items.get().owner == people["sam"]


def test_without_scripts_it_is_a_page_like_any_other(robin, films):
    answer = robin.post(PAGE, {"q": UPC})
    assert answer.status_code == 302 and answer["Location"] == PAGE
    assert "Heat is in Films now." in robin.get(PAGE).text


# ---- when someone is asked


def test_a_second_copy_is_only_added_when_it_is_meant(robin, films, web):
    scan(robin)
    before = len(web.asked)
    page = scan(robin)
    assert asked(page).kind == "ask" and "Is it another copy?" in page.text and films.items.get().copies == 1
    assert len(web.asked) == before  # nobody has to be asked for that
    film = films.items.get()
    page = robin.post(PAGE, {"more": film.pk}, headers={"X-Fragment": "1"})
    assert "That makes 2 copies of Heat." in page.text and films.items.get().copies == 2
    assert asked(scan(robin, again=1)).kind == "done" and films.items.count() == 2


def test_one_that_was_added_without_its_barcode_is_noticed_too(robin, films):
    Item.objects.create(collection=films, title="Heat", source="tmdb", source_id="movie/949")
    source_id = lookup.find("screen", UPC).candidates[0].source_id
    Item.objects.update(source_id=source_id)
    assert "Is it another copy?" in scan(robin).text and films.items.count() == 1


def test_someone_elses_copy_is_only_told(client, people, films, make):
    theirs = make("Alex's films", "dvds", "alex")
    theirs.memberships.create(user=people["robin"], role="viewer")
    Item.objects.create(collection=theirs, title="Heat", identifier=UPC)
    client.force_login(people["robin"])
    page = scan(client)
    assert asked(page).kind == "done" and "Alex has it too, in Alex&#x27;s films." in page.text


def test_several_collections_of_a_type_are_offered_until_one_is_for_all(robin, films, make):
    other = make("Cartoons", "dvds")
    page = scan(robin)
    assert asked(page).says == "Where does it go?" and {one.pk for one in asked(page).shelves} == {films.pk, other.pk}
    signed = asked(page).found[0].signed
    put = {"put": f"1:{other.pk}", "candidate-1": signed, "always": "1"}
    page = robin.post(PAGE, put, headers={"X-Fragment": "1"})
    assert "Heat is in Cartoons now." in page.text and "go in Cartoons without asking" in page.text
    other.items.all().delete()
    assert asked(scan(robin)).kind == "done" and other.items.count() == 1
    robin.post(PAGE, {"forget": "screen"})
    other.items.all().delete()
    assert asked(scan(robin)).kind == "ask"


def test_films_of_one_name_are_for_someone_to_choose(robin, films, web):
    again = {"media_type": "movie", "id": 950, "title": "Heat", "release_date": "1986-01-01"}
    web.answers["search/multi"] = {"results": [*TMDB_SEARCH["results"], again]}
    assert asked(scan(robin)).kind == "done"  # the shop says which year
    films.items.all().delete()
    web.answers["upcitemdb.com"] = {"items": [{**SHOP["items"][0], "title": "Heat (DVD)"}]}
    page = scan(robin, "724384260958")
    assert asked(page).kind == "ask" and len(asked(page).found) == 2 and not films.items.exists()


def test_what_nobody_has_a_collection_for(robin, films, web):
    web.answers["upcitemdb.com"] = {"items": [{"ean": UPC, "title": "Catan Board Game"}]}
    page = scan(robin)
    assert "sold as “Catan Board Game”" in page.text
    assert f"{reverse('collection_new')}?type=board-games" in page.text
    assert "item_new" not in page.text and not Item.objects.exists()


def test_anything_else_goes_where_any_product_does_but_not_unasked(robin, people, films, web):
    kind = CollectionType.objects.create(slug="kitchen", name="Kitchen", noun="tool", lookup="barcode")
    kitchen = Collection.objects.create(owner=people["robin"], name="Kitchen", type=kind)
    web.answers["upcitemdb.com"] = {"items": [{"ean": UPC, "title": "A toaster"}]}
    page = scan(robin)
    assert asked(page).kind == "ask" and "Add to Kitchen" in page.text and not kitchen.items.exists()


def test_a_graphic_novel_goes_with_the_comics(robin, shelf, make, web):
    comics = make("Comics", "comics")
    book = OPEN_LIBRARY[f"ISBN:{ISBN}"]
    web.answers["openlibrary.org"] = {f"ISBN:{ISBN}": {**book, "subjects": [{"name": "Graphic novels"}]}}
    assert "is in Comics now" in scan(robin, ISBN).text and comics.items.count() == 1
    web.answers["openlibrary.org"] = OPEN_LIBRARY


def test_a_novel_never_goes_with_the_comics(robin, make, web):
    comics = make("Comics", "comics")
    web.answers["openlibrary.org"] = OPEN_LIBRARY
    page = scan(robin, ISBN)
    assert asked(page).kind == "ask" and not comics.items.exists()
    assert f"{reverse('collection_new')}?type=books" in page.text


# ---- what is no product


def test_a_sticker_or_a_label_leads_to_what_it_is_on(robin, people, book):
    book.tags.create(code="0042")
    assert "The Hobbit" in scan(robin, "0042").text
    box = Place.objects.create(name="Box 1", user=people["robin"])
    assert reverse("place_scan", args=[box.pk]) in scan(robin, box.code).text
    page = scan(robin, "0043")
    assert asked(page).unknown and reverse("tag_put") in page.text


# ---- opening it from elsewhere


def test_opening_the_page_with_a_barcode_adds_nothing(robin, films):
    page = robin.get(PAGE, {"q": UPC})
    assert "This goes in Films." in page.text and "Add to Films" in page.text and not films.items.exists()
    assert "data-start" not in page.text
    put = {"put": f"1:{films.pk}", "candidate-1": asked(page).found[0].signed}
    assert robin.post(PAGE, put).status_code == 302 and films.items.get().title == "Heat"


def test_a_scan_in_the_wrong_collection_leads_here(robin, shelf, films):
    page = robin.get(reverse("item_find", args=[shelf.pk]), {"q": UPC}).text
    assert "This doesn't look like a book." in page and f"{PAGE}?q={UPC}" in page
    assert f"{PAGE}?q=" not in robin.get(reverse("item_find", args=[films.pk]), {"q": UPC}).text


# ---- who may, and undoing


def test_nobody_adds_to_what_they_only_see(client, people, films):
    signed = lookup.find("screen", UPC).candidates[0].signed
    put = {"put": f"1:{films.pk}", "candidate-1": signed}
    client.force_login(people["sam"])
    assert client.post(PAGE, put).status_code == 404
    films.memberships.create(user=people["sam"], role="viewer")
    assert client.post(PAGE, put).status_code == 403
    assert asked(scan(client)).kind == "ask" and not films.items.exists()
    assert client.post(PAGE, {"put": "1:x", "candidate-1": "made up"}).status_code == 404


def test_adding_is_undone(robin, people, client, films):
    action = scan(robin).context["log"][0]["action"]
    page = robin.post(PAGE, {"undo": action}, headers={"X-Fragment": "1"})
    assert "Adding Heat is undone." in page.text and not films.items.exists() and not page.context["log"]
    assert asked(robin.post(PAGE, {"undo": action}, headers={"X-Fragment": "1"})).kind == "problem"


# ---- cards


def test_a_card_is_known_by_its_picture(client, people, sources, listed, binder):  # noqa: F811
    client.force_login(people["robin"])
    page = client.get(PAGE)
    assert "data-seen" in page.text and "a card in the frame" in page.text
    page = client.post(PAGE, {"q": "", "picture": fingerprint(drawn(2)).hex()}, headers={"X-Fragment": "1"})
    card = asked(page).found[0]
    assert asked(page).kind == "ask" and card.title == "Lightning Bolt" and not binder.items.exists()
    put = {"put": f"1:{binder.pk}", "candidate-1": card.signed, "copies-1": "2"}
    for total in (2, 4):  # the same card again is counted
        client.post(PAGE, put)
        assert binder.items.get().copies == total


def test_only_one_that_needs_no_choice_is_clear():
    some = lookup.Candidate("Heat", "tmdb", "1", year=1995)
    assert everywhere.clear(lookup.Result("", candidates=[some]), "screen") is None
    sold = lookup.Result("", candidates=[some], product="Heat Season 1 DVD")
    assert everywhere.clear(sold, "screen") is None
