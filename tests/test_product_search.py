"""Finding a product to add by what someone knows of it, and by scanning it."""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.contrib.staticfiles import finders
from django.urls import reverse

from hoardstuff import lookup, siteconfig
from hoardstuff.inventory.models import Collection, CollectionType
from hoardstuff.lookup import Words
from hoardstuff.plugins.included.open_library import OpenLibrary

from .conftest import Answer
from .test_lookup import ISBN, TMDB_SEARCH, UPC, WIKIDATA_GAME

pytestmark = pytest.mark.django_db

HOBBIT = {"key": "/works/OL27W", "title": "The Hobbit", "author_name": ["J. R. R. Tolkien"], "first_publish_year": 1937}
EDITIONS = {"size": 2, "entries": [
    {"key": "/books/OL1M", "title": "The Hobbit", "publishers": ["Allen & Unwin"], "publish_date": "1937"},
    {"key": "/books/OL2M", "title": "The Hobbit", "subtitle": "or There and Back Again", "covers": [-1, 77],
     "publishers": ["Houghton Mifflin"], "publish_date": "May 1999", "isbn_10": ["0-261-10221-4"],
     "physical_format": "Mass Market Paperback", "languages": [{"key": "/languages/eng"}], "number_of_pages": 310},
]}  # fmt: skip


def _asked(web, address):
    """What was sent with each request to *address*."""
    return [
        {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}
        for url, _ in web.asked
        if address in url
    ]


def test_books_by_author_publisher_and_year(web):
    web.answers["search.json"] = {"docs": [HOBBIT] * 10}
    result = lookup.find("books", Words(title="hobbit", maker="Tolkien, J.", publisher="Allen & Unwin", year=1937), 2)
    asked = _asked(web, "search.json")[0]
    assert asked["q"] == "title:(hobbit) author:(Tolkien J) publisher:(Allen Unwin) publish_year:1937"
    assert asked["page"] == "2" and result.more


def test_music_looks_for_each_word_everywhere(web):
    lookup.find("music", 'björk "one little')
    strict, loose = (asked["query"] for asked in _asked(web, "ws/2/release"))
    assert strict.startswith('(release:"björk" OR artist:"björk" OR label:"björk" OR catno:"björk") AND (')
    assert " AND " not in loose and '""' not in strict


def test_music_by_label_and_year(web):
    lookup.find("music", Words(publisher="4AD", year=1984))
    assert _asked(web, "ws/2/release")[0]["query"] == 'label:"4AD" AND date:1984*'


def test_films_by_whoever_made_them(web):
    siteconfig.save("tmdb_key", "short-key")
    film = TMDB_SEARCH["results"][1]
    web.answers["search/person"] = {"results": [{"id": 638, "name": "Michael Mann"}]}
    web.answers["person/638/combined_credits"] = {
        "cast": [],
        "crew": [
            {**film, "job": "Director"}, {**film, "id": 1, "title": "Collateral", "job": "Director"},
            {**film, "id": 2, "title": "Heat 2", "job": "Producer"},
        ],
    }  # fmt: skip
    assert [c.title for c in lookup.find("screen", Words(maker="michael mann", title="heat")).candidates] == ["Heat"]
    web.answers["search/multi"] = {"results": [{"media_type": "person", "id": 638, "name": "Michael Mann"}]}
    assert {c.title for c in lookup.find("screen", "michael mann").candidates} == {"Heat", "Collateral"}


def test_games_by_designer_come_from_wikidata(web):
    siteconfig.save("bgg_token", "tok")
    web.answers["srsearch=Klaus"] = {"query": {"search": [{"title": "Q61877"}]}}
    web.answers["srsearch=haswbstatement"] = {"query": {"search": [{"title": "Q17271"}]}}
    web.answers["ids=Q17271"] = {"entities": {"Q17271": WIKIDATA_GAME}}
    assert lookup.find("boardgames", Words(maker="Klaus Teuber")).candidates[0].title == "Catan"
    assert "P287=Q61877" in _asked(web, "list=search")[1]["srsearch"]
    assert not any("boardgamegeek" in url for url, _ in web.asked)


def test_a_maker_nobody_knows_finds_nothing_rather_than_everything(web):
    web.answers["list=search"] = {"query": {"search": []}}
    assert not lookup.find("screen", Words(maker="Nobody Atall")).candidates


def test_choosing_an_edition(client, people, shelf, web, monkeypatch):
    web.answers["search.json"] = {"docs": [HOBBIT]}
    web.answers["works/OL27W/editions.json"] = EDITIONS
    client.force_login(people["robin"])
    url = reverse("item_find", args=[shelf.pk])
    work = client.get(url, {"title": "hobbit"}).context["result"].candidates[0]
    assert work.has_editions
    page = client.get(url, {"editions": work.signed})
    first, second = page.context["result"].candidates
    assert (first.source_id, first.identifier, first.year, first.maker) == (
        "OL2M", "9780261102217", 1999, "J. R. R. Tolkien",
    )  # fmt: skip
    assert (first.data["format"], first.data["language"]) == ("Paperback", "English")
    assert first.cover_url.endswith("/77-L.jpg") and not first.has_editions
    assert second.identifier == "" and "9780261102217" in page.text
    narrowed = client.get(url, {"editions": work.signed, "publisher": "allen", "year": "1937"})
    assert [c.source_id for c in narrowed.context["result"].candidates] == ["OL1M"]
    assert client.get(url, {"editions": "made:up"}).status_code == 404

    def broken(*_):
        raise KeyError("publisher")

    monkeypatch.setattr(OpenLibrary, "editions", broken)
    assert "sent something that can&#x27;t be read" in client.get(url, {"editions": work.signed}).text


def test_a_barcode_nobody_knows_is_kept_when_the_thing_is_found_by_name(client, people, shelf, web):
    client.force_login(people["robin"])
    url = reverse("item_find", args=[shelf.pk])
    nothing = client.get(url, {"q": UPC})
    assert f'name="code" value="{UPC}"' in nothing.text and "starts with 978" in nothing.text
    assert "starts with 978" not in client.get(url, {"q": ISBN}).text
    web.answers["search.json"] = {"docs": [HOBBIT]}
    assert client.get(url, {"q": "hobbit", "code": UPC}).context["result"].candidates[0].identifier == UPC
    assert client.get(url, {"q": "hobbit", "code": "<b>"}).context["result"].candidates[0].identifier == ""


def test_results_have_pages(client, people, shelf, web):
    client.force_login(people["robin"])
    url = reverse("item_find", args=[shelf.pk])
    web.answers["search.json"] = {"docs": [HOBBIT] * 10}
    assert "?q=hobbit&amp;page=2#results" in client.get(url, {"q": "hobbit"}).text
    web.answers["search.json"] = Answer({"docs": []})
    for page in ("3", "0", "x", "²", "99999"):
        assert client.get(url, {"q": "hobbit", "page": page}).status_code == 200


def test_filling_in_by_hand_starts_with_what_was_typed(client, people, shelf, web):
    client.force_login(people["robin"])
    page = client.get(reverse("item_find", args=[shelf.pk]), {"title": "Q & A", "maker": "Swarup"})
    assert page.context["by_hand"] == "title=Q+%26+A&maker=Swarup"
    form = client.get(f"{reverse('item_new', args=[shelf.pk])}?{page.context['by_hand']}")
    assert 'value="Q &amp; A"' in form.text and 'value="Swarup"' in form.text


def test_only_the_adding_page_may_run_the_barcode_reader(client, people, shelf):
    client.force_login(people["robin"])
    page = client.get(reverse("item_find", args=[shelf.pk]))
    policy = page.headers["Content-Security-Policy"]
    assert "script-src 'self' 'wasm-unsafe-eval'" in policy and "object-src 'none'" in policy
    assert "wasm" not in client.get(reverse("home")).headers["Content-Security-Policy"]
    for name in ("reader.js", "reader.wasm"):
        assert f"vendor/zxing-wasm/{name}" in page.text and finders.find(f"vendor/zxing-wasm/{name}")


def test_types_looked_up_only_by_barcode_have_no_search_by_name(client, people):
    kind = CollectionType.objects.create(slug="tins", name="Tins", noun="tin", lookup="barcode")
    tins = Collection.objects.create(owner=people["robin"], name="Tins", type=kind)
    client.force_login(people["robin"])
    page = client.get(reverse("item_find", args=[tins.pk]))
    assert "Search by" not in page.text and "open-camera" in page.text
