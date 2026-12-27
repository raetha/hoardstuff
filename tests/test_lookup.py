"""The sources' answers here follow their documentation, cut down to what is read from them."""

import socket
import threading

import hoardstuff_service_open_library as open_library
import pytest
import requests
from django.urls import reverse

from hoardstuff import lookup, siteconfig
from hoardstuff.inventory import covers
from hoardstuff.inventory.models import Item
from hoardstuff.lookup import http

from .conftest import Answer

ISBN, UPC = "9780441013593", "036000291452"

OPEN_LIBRARY = {
    f"ISBN:{ISBN}": {
        "url": "https://openlibrary.org/books/OL1M/Dune", "key": "/books/OL1M", "title": "Dune",
        "authors": [{"url": "https://openlibrary.org/authors/OL79034A", "name": "Frank Herbert"}],
        "number_of_pages": 528, "publishers": [{"name": "Ace Books"}], "publish_date": "August 2, 2005",
        "subjects": [{"name": "Science fiction", "url": "https://openlibrary.org/subjects/sf"}],
        "cover": {"small": "https://covers.example/S.jpg", "large": "https://covers.example/L.jpg"},
    }
}  # fmt: skip
MUSICBRAINZ = {
    "count": 1,
    "releases": [{
        "id": "b84ee12a-09ef-421b-82de-0441a926375b", "score": 100, "title": "Homogenic", "date": "1997-09-22",
        "country": "GB", "barcode": UPC, "artist-credit": [{"name": "Björk", "artist": {"name": "Björk"}}],
        "label-info": [{"catalog-number": "TPLP71CD", "label": {"name": "One Little Indian"}}],
        "track-count": 2, "media": [{"format": "CD", "disc-count": 0, "track-count": 2}],
    }],
}  # fmt: skip
MUSICBRAINZ_ONE = {
    "id": "b84ee12a-09ef-421b-82de-0441a926375b", "title": "Homogenic",
    "media": [{"format": "CD", "tracks": [
        {"number": "1", "title": "Hunter", "length": 255000}, {"number": "2", "title": "Jóga", "length": None},
    ]}],
}  # fmt: skip
SHOP = {"code": "OK", "total": 1, "items": [{
    "ean": "0" + UPC, "title": "Heat (Blu-ray + Digital) [1995] - Widescreen", "brand": "Warner Bros.",
    "description": "", "images": ["http://insecure.example/x.jpg", "https://shop.example/heat.jpg"],
}]}  # fmt: skip
TMDB_SEARCH = {"results": [
    {"media_type": "person", "id": 5, "name": "Heat Miser"},
    {"media_type": "movie", "id": 949, "title": "Heat", "release_date": "1995-12-15", "overview": "Crime.",
     "poster_path": "/heat.jpg"},
]}  # fmt: skip
TMDB_MOVIE = {
    "id": 949, "title": "Heat", "release_date": "1995-12-15", "poster_path": "/heat.jpg",
    "belongs_to_collection": {"id": 1, "name": "Heat Collection"}, "runtime": 170,
    "genres": [{"id": 80, "name": "Crime"}], "production_companies": [{"name": "Regency"}],
    "credits": {"cast": [{"name": "Al Pacino"}, {"name": "Robert De Niro"}],
                "crew": [{"job": "Director", "name": "Michael Mann"}, {"job": "Editor", "name": "Someone"}]},
}  # fmt: skip
BGG_SEARCH = b"""<items total="2">
<item type="boardgameexpansion" id="926"><name type="primary" value="Catan: Seafarers"/></item>
<item type="boardgame" id="13"><name type="primary" value="CATAN"/><yearpublished value="1995"/></item></items>"""
BGG_THING = b"""<items><item type="boardgame" id="13"><image>https://cf.geekdo-images.example/catan.jpg</image>
<name type="alternate" value="Settlers"/><name type="primary" value="CATAN"/>
<description>Trade &amp;amp; build</description>
<yearpublished value="1995"/><minplayers value="3"/><maxplayers value="4"/><playingtime value="120"/>
<minage value="10"/>
<link type="boardgamedesigner" id="11" value="Klaus Teuber"/><link type="boardgamemechanic" id="1" value="Trading"/>
<statistics><ratings><averageweight value="2.2896"/></ratings></statistics></item></items>"""


def _claim(value, **more):
    return {"mainsnak": {"snaktype": "value", "datavalue": {"value": value}}, "rank": "normal", **more}


WIKIDATA_GAME = {"id": "Q17271", "labels": {"en": {"value": "Catan"}}, "claims": {
    "P287": [_claim({"id": "Q61877"})], "P1872": [_claim({"amount": "+3", "unit": "1"})],
    "P1873": [_claim({"amount": "+9", "unit": "1"}, rank="deprecated"), _claim({"amount": "+4", "unit": "1"})],
    "P577": [_claim({"time": "+1995-00-00T00:00:00Z"}), {"mainsnak": {"snaktype": "somevalue"}, "rank": "normal"}],
}}  # fmt: skip


pytestmark = pytest.mark.django_db


def test_book_by_isbn(web):
    web.answers["openlibrary.org/api/books"] = OPEN_LIBRARY
    result = lookup.find("books", "0-441-01359-7")
    book = result.candidates[0]
    assert result.certain
    assert (book.title, book.maker, book.year, book.identifier) == ("Dune", "Frank Herbert", 2005, ISBN)
    assert book.data["pages"] == 528 and book.cover_url.endswith("L.jpg")


def test_second_source_is_asked_when_the_first_fails(web):
    web.answers["openlibrary.org"] = Answer(b"", 503)
    web.answers["googleapis.com"] = {"items": [{"id": "x", "volumeInfo": {
        "title": "Dune", "authors": ["Frank Herbert"], "publishedDate": "2005-08-02",
        "imageLinks": {"thumbnail": "http://books.google.com/x"}}}]}  # fmt: skip
    result = lookup.find("books", ISBN)
    assert result.candidates[0].cover_url == "https://books.google.com/x"
    assert result.problems == ["Open Library answered with an error (503)."]


def test_a_wrong_key_for_google_books_is_said_plainly(web):
    web.answers["googleapis.com"] = Answer({"error": {"code": 400, "status": "INVALID_ARGUMENT"}}, 400)
    assert "Google Books answered with an error (400)." in lookup.find("books", ISBN).problems
    siteconfig.save("google_books_key", "wrong")
    assert "Google Books refused the request. Check its key." in lookup.find("books", ISBN).problems


def test_a_film_with_just_that_name_comes_first(web):
    siteconfig.save("tmdb_key", "k")
    films = [("Heat Wave", 1), ("Heatwave", 2), ("Heat", 949)]
    web.answers["search/multi"] = {"results": [{"media_type": "movie", "id": n, "title": t} for t, n in films]}
    assert [c.title for c in lookup.find("screen", "heat").candidates[:3]] == ["Heat", "Heat Wave", "Heatwave"]


def test_album_by_barcode_gets_its_tracks_when_picked(web):
    web.answers["ws/2/release/b84ee12a"] = MUSICBRAINZ_ONE
    web.answers["ws/2/release"] = MUSICBRAINZ
    album = lookup.find("music", UPC).candidates[0]
    assert (album.title, album.maker, album.year) == ("Homogenic", "Björk", 1997)
    assert (album.data["format"], album.data["catalogue_number"]) == ("CD", "TPLP71CD")
    assert lookup.enrich(album).data["tracks"] == "1. Hunter (4:15)\n2. Jóga"


def test_the_disc_comes_before_a_download_with_its_barcode(web):
    disc = MUSICBRAINZ["releases"][0]
    download = {**disc, "id": "a-download", "media": [{"format": "Digital Media"}]}
    web.answers["ws/2/release"] = {"releases": [download, disc]}
    assert [c.data["format"] for c in lookup.find("music", UPC).candidates] == ["CD", "Digital"]


@pytest.mark.parametrize("status", [503, 504])
def test_a_busy_source_is_asked_again(web, monkeypatch, status):
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        web.answers["ws/2/release"] = MUSICBRAINZ

    monkeypatch.setattr("hoardstuff.lookup.http.time.sleep", sleep)
    web.answers["ws/2/release"] = Answer(b"", status)
    assert lookup.find("music", UPC).candidates[0].title == "Homogenic"
    assert len(waits) == 1


def test_film_barcode_goes_through_the_shop_title(web):
    siteconfig.save("tmdb_key", "short-key")
    web.answers["upcitemdb.com"] = SHOP
    web.answers["search/multi"] = TMDB_SEARCH
    web.answers["movie/949"] = TMDB_MOVIE
    result = lookup.find("screen", UPC)
    assert "query=Heat&" in next(url for url, _ in web.asked if "search/multi" in url)
    assert result.product.startswith("Heat (Blu-ray") and not result.certain
    film = lookup.enrich(result.candidates[0])
    assert (film.title, film.maker, film.identifier) == ("Heat", "Michael Mann", UPC)
    assert film.data["format"] == "Blu-ray" and film.data["runtime"] == 170


def test_board_games_from_boardgamegeek_need_its_token(web):
    siteconfig.save("bgg_token", "tok")
    web.answers["xmlapi2/search"] = BGG_SEARCH
    web.answers["xmlapi2/thing"] = BGG_THING
    game = lookup.find("boardgames", "Catan").candidates[0]
    assert (game.title, game.maker, game.year) == ("CATAN", "Klaus Teuber", 1995)
    assert (game.data["min_players"], game.data["complexity"]) == (3, "2.3")
    assert all(headers["Authorization"] == "Bearer tok" for _, headers in web.asked)


def test_board_games_without_a_token_come_from_wikidata(web):
    web.answers["list=search"] = {"query": {"search": [{"title": "Q17271"}]}}
    web.answers["ids=Q17271"] = {"entities": {"Q17271": WIKIDATA_GAME}}
    web.answers["ids=Q61877"] = {"entities": {"Q61877": {"labels": {"en": {"value": "Klaus Teuber"}}}}}
    game = lookup.find("boardgames", "Catan").candidates[0]
    assert (game.title, game.maker, game.year) == ("Catan", "Klaus Teuber", 1995)
    assert game.data["max_players"] == 4  # not the deprecated value


@pytest.mark.parametrize(
    ("shop", "title"),
    [
        ("Catan Family Strategy Board Game: 5th Edition for Ages 10 and up  from Asmodee", "Catan"),
        ("Ticket to Ride - Board Game", "Ticket to Ride"),
        ("Heat (Blu-ray + Digital) [1995] - Widescreen", "Heat"),
        ("Catan Board Game", "Catan"),
        ("Mad Max: Fury Road 4K Ultra HD", "Mad Max: Fury Road"),
        ("DVD", "DVD"),
    ],
)
def test_shop_titles(shop, title):
    assert lookup.product_title(shop, "boardgames") == title


def test_shop_titles_of_films_keep_words_that_games_lose():
    assert lookup.product_title("The Family Stone (DVD)", "screen") == "The Family Stone"


def test_a_shop_title_is_never_added_unseen_where_a_better_source_exists(web):
    web.answers["upcitemdb.com"] = SHOP
    result = lookup.find("screen", UPC)
    assert result.candidates[0].source == "upcitemdb" and not result.certain
    assert lookup.find("barcode", UPC).certain


def test_source_that_cannot_be_reached_is_named_not_raised():
    result = lookup.find("books", "Dune")
    assert not result.candidates
    assert "Open Library could not be reached." in result.problems


def test_answers_are_kept_and_contact_is_only_sent_when_given(web):
    web.answers["openlibrary.org"] = OPEN_LIBRARY
    lookup.find("books", ISBN)
    lookup.find("books", ISBN)
    assert len(web.asked) == 1
    assert "@" not in web.asked[0][1]["User-Agent"]


def test_find_page_adds_what_was_found_with_its_cover(client, people, shelf, web, picture):
    web.answers["openlibrary.org/api/books"] = OPEN_LIBRARY
    web.answers["covers.example"] = picture()
    client.force_login(people["robin"])
    page = client.get(reverse("item_find", args=[shelf.pk]), {"q": ISBN}, headers={"X-Fragment": "1"})
    signed = page.context["result"].candidates[0].signed
    assert "data-certain" in page.text
    client.post(reverse("item_quick_add", args=[shelf.pk]), {"candidate": signed})
    item = shelf.items.get()
    assert (item.title, item.source, bool(item.cover)) == ("Dune", "openlibrary", True)
    again = client.get(reverse("item_find", args=[shelf.pk]), {"q": ISBN}, headers={"X-Fragment": "1"})
    assert "You already have this" in again.text and "data-certain" not in again.text


def test_checking_first_fills_the_form(client, people, shelf, web):
    client.force_login(people["robin"])
    signed = lookup.Candidate("Dune", "openlibrary", maker="Frank Herbert", data={"pages": 5, "bogus": 1}).signed
    url = reverse("item_new", args=[shelf.pk])
    assert 'value="Frank Herbert"' in client.post(url, {"candidate": signed}).text
    assert not shelf.items.exists()
    client.post(url, {"candidate": signed, "save": "1", "title": "Dune!", "copies": "1", "data_pages": "5"})
    item = shelf.items.get()
    assert (item.title, item.source, item.data) == ("Dune!", "openlibrary", {"pages": 5})


def test_an_edition_says_more_than_its_search_result(web):
    web.answers |= {
        "openlibrary.org/api/books": OPEN_LIBRARY,
        "openlibrary.org/books/OL1M.json": {
            "physical_format": "Mass Market Paperback", "edition_name": "40th anniversary", "series": ["Dune ; bk. 1"],
            "languages": [{"key": "/languages/eng"}], "works": [{"key": "/works/OL2W"}],
        },
        "openlibrary.org/works/OL2W.json": {"description": {"type": "/type/text", "value": "Sand."}},
    }  # fmt: skip
    found = lookup.enrich(lookup.find("books", ISBN).candidates[0])
    assert (found.series, found.series_number, found.data["edition"]) == ("Dune", "1", "40th anniversary")
    assert (found.data["format"], found.data["language"], found.data["summary"]) == ("Paperback", "English", "Sand.")
    assert found.pictures[:2] == [
        "https://covers.example/L.jpg",
        f"https://covers.openlibrary.org/b/isbn/{ISBN}-L.jpg?default=false",
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Discworld ; 8", ("Discworld", "8")), ("Discworld (Book 8)", ("Discworld", "8")),
        ("Discworld, #8.5", ("Discworld", "8.5")), ("Discworld vol. 8", ("Discworld", "8")),
        ("Penguin 60s", ("Penguin 60s", "")), ("Area 51", ("Area 51", "")), ("", ("", "")),
    ],
)  # fmt: skip
def test_series_statements(text, expected):
    assert open_library._series(text) == expected


def test_each_source_can_be_asked_again(web):
    siteconfig.save("tmdb_key", "k")
    siteconfig.save("bgg_token", "t")
    volume = {"id": "g1", "volumeInfo": {
        "title": "Dune", "description": "<p>Sand &amp; worms</p>", "language": "en",
        "imageLinks": {"thumbnail": "http://b.example/t", "large": "http://b.example/l"},
    }}  # fmt: skip
    web.answers |= {
        "openlibrary.org/api/books": {"OLID:OL1M": OPEN_LIBRARY[f"ISBN:{ISBN}"]},
        "books/v1/volumes/g1": volume,
        "ws/2/release/b84": MUSICBRAINZ_ONE,
        "api.themoviedb.org/3/movie/949": TMDB_MOVIE,
        "xmlapi2/thing": BGG_THING,
        "action=wbgetentities": {"entities": {"Q17271": WIKIDATA_GAME}},
    }
    assert lookup.again("openlibrary", "OL1M", "books").title == "Dune"
    book = lookup.again("googlebooks", "g1", "books")
    assert (book.data["summary"], book.pictures) == ("Sand & worms", ["https://b.example/l", "https://b.example/t"])
    assert "Hunter" in lookup.again("musicbrainz", MUSICBRAINZ_ONE["id"], "music").data["tracks"]
    film = lookup.again("tmdb", "movie/949", "screen")
    assert (film.title, film.maker, film.series) == ("Heat", "Michael Mann", "Heat")
    assert film.pictures[0].endswith("/original/heat.jpg")
    assert lookup.again("bgg", "13", "boardgames").title == "CATAN"
    assert lookup.again("wikidata", "Q17271", "boardgames").title == "Catan"
    assert "upcitemdb" not in lookup.asked_again()
    web.answers.clear()
    lookup.http.cache.clear()
    assert lookup.again("musicbrainz", "gone", "music") is None


def test_a_made_up_result_is_refused(client, people, shelf):
    client.force_login(people["robin"])
    answer = client.post(reverse("item_quick_add", args=[shelf.pk]), {"candidate": "made:up"})
    assert answer.status_code == 404 and not Item.objects.exists()


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "fd00::1"])
def test_covers_are_never_fetched_from_this_network(monkeypatch, address):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", (address, 443))])
    with pytest.raises(covers.BadPicture):
        covers.download("https://innocent.example/x.jpg")


def test_cover_redirects_are_followed_one_checked_step_at_a_time(web, picture):
    web.answers["coverartarchive.org"] = Answer(b"", 307, {"Location": "http://archive.org/x.jpg"})
    web.answers["archive.org/x.jpg"] = picture()
    assert covers.download("https://coverartarchive.org/front")[:4] == b"\x89PNG"


def test_no_cover_dot_is_not_a_cover(picture):
    with pytest.raises(covers.BadPicture):
        covers.read(picture(size=(1, 1)))


def test_pacing_makes_the_second_request_wait(monkeypatch):
    from hoardstuff.lookup import http

    slept = []
    monkeypatch.setattr(http.time, "sleep", lambda s: slept.append(s) or http.cache.clear())
    http._wait_turn("Open Library", 1)
    http._wait_turn("Open Library", 1)
    assert slept == [0.1]


@pytest.mark.parametrize("status", [401, 429, 500])
def test_what_a_source_refuses_is_in_the_log_without_its_key(db, web, caplog, status):
    web.answers["https://films.example"] = Answer(b"", status)
    with pytest.raises(lookup.SourceError):
        http.fetch("Films", "https://films.example/3", {"api_key": "hunter2"})
    assert f"Films answered {status}" in caplog.text and "hunter2" not in caplog.text


def test_wikidata_that_could_not_search_has_not_found_nothing(db, web, caplog):
    busy = Answer({"error": {"code": "cirrussearch-too-busy-error"}}, 200)
    busy.headers = {"MediaWiki-API-Error": "cirrussearch-too-busy-error"}
    web.answers["wikidata.org"] = busy
    with pytest.raises(lookup.SourceError, match="too-busy"):
        http.fetch("Wikidata", "https://www.wikidata.org/w/api.php")
    assert len(web.asked) == 3 and "too-busy" in caplog.text
    web.answers["wikidata.org"] = {"query": {}}
    assert http.fetch("Wikidata", "https://www.wikidata.org/w/api.php")  # the error wasn't kept


@pytest.mark.parametrize("ends", ["stalls", "is cut off", "drips"])
def test_an_answer_that_breaks_off_halfway_is_said(monkeypatch, ends):
    """A real server, since what goes wrong there depends on the libraries underneath."""
    server = socket.create_server(("127.0.0.1", 0))
    done = threading.Event()

    def answer():
        there, _address = server.accept()
        with there:
            there.recv(4096)
            there.send(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n{")
            while ends != "is cut off" and not done.wait(0.05):
                if ends == "drips":
                    there.send(b" ")

    thread = threading.Thread(target=answer)
    thread.start()
    address = "http://{}:{}/".format(*server.getsockname())
    try:
        with requests.Session() as session:
            session.trust_env = False
            with (
                pytest.raises(http.SourceError, match="Somewhere could not be reached"),
                http.reaching("Somewhere"),
                session.get(address, stream=True, timeout=0.2) as found,
            ):
                http.body_of(found, 1000, within=0.5)
    finally:
        done.set()
        thread.join()
        server.close()
