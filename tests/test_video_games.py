"""The answers here follow IGDB's and Wikidata's documentation, cut down to what is read from them."""

import json

import pytest
import requests
from django.urls import reverse

from hoardstuff import connections, lookup, siteconfig
from hoardstuff.connections.models import Connection
from hoardstuff.importing.filling import fill
from hoardstuff.inventory.builtin_types import BUILTIN_TYPES
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lookup import Words, platforms

from .conftest import Answer
from .test_lookup import UPC, _claim

pytestmark = pytest.mark.django_db

ZELDA = {
    "id": 7346, "name": "Breath of the Wild", "first_release_date": 1488499200, "summary": "Link wakes up.",
    "url": "https://www.igdb.com/games/botw", "cover": {"id": 1, "image_id": "co3p2d"},
    "game_type": {"id": 0, "type": "Main Game"}, "collections": [{"id": 1, "name": "The Legend of Zelda"}],
    "platforms": [{"id": 41, "name": "Wii U"}, {"id": 130, "name": "Nintendo Switch"}, {"id": 9, "name": "Toaster"}],
    "release_dates": [{"id": 1, "y": 2017, "platform": {"id": 41, "name": "Wii U"}},
                      {"id": 2, "y": 2018, "platform": {"id": 130, "name": "Nintendo Switch"}},
                      {"id": 3, "platform": {"id": 130, "name": "Nintendo Switch"}}],
    "genres": [{"id": 31, "name": "Adventure"}], "game_modes": [{"id": 1, "name": "Single player"}],
    "involved_companies": [
        {"id": 1, "developer": True, "publisher": False, "company": {"id": 70, "name": "Nintendo EPD"}},
        {"id": 2, "developer": False, "publisher": True, "company": {"id": 71, "name": "Nintendo"}}],
    "age_ratings": [{"id": 1, "organization": {"name": "PEGI"}, "rating_category": {"rating": "12"}},
                    {"id": 2, "organization": {"name": "CERO"}, "rating_category": {"rating": "B"}},
                    {"id": 3, "organization": {"name": "ESRB"}, "rating_category": {"rating": "E10"}}],
    "multiplayer_modes": [{"id": 9, "offlinemax": 1, "onlinemax": 4}],
}  # fmt: skip
WIKIDATA = {"id": "Q1", "labels": {"en": {"value": "Breath of the Wild"}}, "claims": {
    "P178": [_claim({"id": "Q2"})], "P400": [_claim({"id": "Q3"}), _claim({"id": "Q4"})],
    "P404": [_claim({"id": "Q5"})], "P852": [_claim({"id": "Q6"})], "P908": [_claim({"id": "Q7"})],
    "P577": [_claim({"time": "+2017-03-03T00:00:00Z"}, qualifiers={"P400": [{"datavalue": {"value": {"id": "Q3"}}}]}),
             _claim({"time": "+2018-01-01T00:00:00Z"}, qualifiers={"P400": [{"datavalue": {"value": {"id": "Q4"}}}]})],
}}  # fmt: skip
NAMES = {"Q2": "Nintendo EPD", "Q3": "Wii U", "Q4": "Nintendo Switch", "Q5": "single-player video game",
         "Q6": "Everyone 10+", "Q7": "PEGI 12"}  # fmt: skip


@pytest.fixture
def igdb(monkeypatch):
    """IGDB with a client id and secret. Its answers are in games, and what it was asked in asked."""
    siteconfig.save("igdb_client_id", "us")
    siteconfig.save("igdb_client_secret", "hush")

    def post(url, data=None, headers=None, **_):
        if "id.twitch.tv" in url:
            post.tokens += 1
            return post.twitch or Answer({"access_token": f"token-{post.tokens}", "expires_in": 5000000})
        post.asked.append((data.decode(), headers))
        return post.games.pop(0) if post.games else Answer([ZELDA])

    post.tokens, post.twitch, post.asked, post.games = 0, None, [], []
    monkeypatch.setattr(requests, "post", post)
    monkeypatch.setattr("hoardstuff.lookup.http._wait_turn", lambda *_: None)
    return post


@pytest.fixture
def games(people):
    return Collection.objects.create(
        owner=people["robin"], name="Games", type=CollectionType.objects.get(slug="video-games")
    )


def test_a_game_from_igdb(igdb):
    game = lookup.find("videogames", 'Breath "of" the; Wild').candidates[0]
    assert (game.title, game.maker, game.year, game.series) == (
        "Breath of the Wild", "Nintendo EPD", 2017, "The Legend of Zelda",
    )  # fmt: skip
    assert game.data["age_rating"] == "ESRB E10, PEGI 12" and game.data["max_players"] == 4
    assert game.platforms == {"Wii U": 2017, "Nintendo Switch": 2018} and game.has_editions
    assert game.cover_full == "https://images.igdb.com/igdb/image/upload/t_1080p/co3p2d.jpg"
    asked, headers = igdb.asked[0]
    assert 'search "Breath of the Wild";' in asked
    assert headers["Client-ID"] == "us" and headers["Authorization"] == "Bearer token-1"
    lookup.find("videogames", "Something else")
    assert igdb.tokens == 1


def test_igdb_is_asked_by_developer_and_year(igdb):
    lookup.find("videogames", Words(maker="nintendo", year=2017))
    assert 'company.name ~ *"nintendo"* & first_release_date >= 1483228800' in igdb.asked[0][0]
    assert "search" not in igdb.asked[0][0]


def test_a_name_that_is_no_game_may_be_its_maker(igdb):
    igdb.games = [Answer([]), Answer([ZELDA])]
    assert lookup.find("videogames", "nintendo").candidates
    assert 'company.name ~ *"nintendo"*' in igdb.asked[1][0]


def test_what_fans_made_of_a_game_comes_after_it(igdb):
    igdb.games = [Answer([{"id": 9, "name": "Zelda Multiplayer", "game_type": {"id": 5, "type": "Mod"}}, ZELDA])]
    assert [c.source_id for c in lookup.find("videogames", "zelda").candidates][:2] == [str(ZELDA["id"]), "9"]


def test_a_token_that_ended_early_is_replaced(igdb):
    igdb.games = [Answer({}, 401), Answer([ZELDA])]
    assert lookup.find("videogames", "zelda").candidates
    assert igdb.asked[1][1]["Authorization"] == "Bearer token-2"


def test_a_wrong_secret_is_said_plainly_and_wikidata_still_asked(igdb, web):
    igdb.twitch = Answer({"status": 403}, 403)
    result = lookup.find("videogames", "zelda")
    assert result.problems == ["Twitch refused the client ID or secret for IGDB. Check both."]
    assert any("wikidata" in url for url, _ in web.asked)


def _wikidata(web):
    web.answers["list=search"] = {"query": {"search": [{"title": "Q1"}]}}
    web.answers["ids=Q1&"] = {"entities": {"Q1": WIKIDATA}}
    web.answers["props=labels&"] = {"entities": {q: {"labels": {"en": {"value": name}}} for q, name in NAMES.items()}}


def test_without_a_key_games_come_from_wikidata(web):
    _wikidata(web)
    game = lookup.find("videogames", "Breath of the Wild").candidates[0]
    assert game.maker == "Nintendo EPD" and game.data["modes"] == ["Single-player"]
    assert game.data["age_rating"] == "ESRB Everyone 10+, PEGI 12"
    assert game.platforms == {"Wii U": 2017, "Nintendo Switch": 2018}
    assert lookup.again("wikidata", "Q1@Nintendo Switch", "videogames").year == 2018


def test_a_scanned_game_gets_the_platform_from_the_shop(web):
    _wikidata(web)
    title = "Breath of the Wild (Nintendo Switch) Video Game"
    web.answers["upcitemdb.com"] = {"items": [{"ean": "0" + UPC, "title": title}]}
    result = lookup.find("videogames", UPC)
    game = result.candidates[0]
    assert (game.data["platform"], game.year, game.identifier) == ("Nintendo Switch", 2018, UPC)
    assert not game.platforms and not result.certain


@pytest.mark.parametrize(
    ("shop", "name", "platform"),
    [
        ("Super Mario Odyssey - Nintendo Switch", "Super Mario Odyssey", "Nintendo Switch"),
        ("Mario Kart World - Nintendo Switch 2", "Mario Kart World", "Nintendo Switch 2"),
        ("Wii Sports (Wii)", "Wii Sports", "Wii"),
        ("Nintendo Switch Sports - Nintendo Switch", "Nintendo Switch Sports", "Nintendo Switch"),
        ("Halo 3 Xbox 360 Video Game", "Halo 3", "Xbox 360"),
        ("Halo Infinite - Xbox Series X, Xbox One", "Halo Infinite", ""),
        ("Elden Ring PlayStation 5 [PS5]", "Elden Ring", "PlayStation 5"),
        ("Tetris", "Tetris", ""),
        ("PlayStation 4", "PlayStation 4", ""),
    ],
)
def test_platforms_in_shop_titles(shop, name, platform):
    assert (lookup.product_title(shop, "videogames"), platforms.from_shop(shop)[1]) == (name, platform)


@pytest.mark.parametrize(
    ("theirs", "ours"),
    [
        ("PC (Microsoft Windows)", "Windows"), ("Xbox Series X and Series S", "Xbox Series X|S"),
        ("Xbox Series X|S", "Xbox Series X|S"), ("Sega Mega Drive/Genesis", "Sega Genesis / Mega Drive"),
        ("Nintendo Entertainment System", "NES"), ("Super Nintendo Entertainment System", "Super Nintendo"),
        ("Nintendo GameCube", "GameCube"), ("macOS", "Mac"), ("New Nintendo 3DS", "Nintendo 3DS"),
        ("TurboGrafx-16/PC Engine", "TurboGrafx-16 / PC Engine"), ("Commodore C64/128/MAX", "Commodore 64"),
        ("Ouya", ""),
    ],
)  # fmt: skip
def test_one_name_for_each_platform(theirs, ours):
    assert platforms.ours(theirs) == ours
    kind = next(kind for kind in BUILTIN_TYPES if kind["slug"] == "video-games")
    assert not ours or ours in kind["fields"][0]["options"]


def test_picking_a_platform_and_keeping_it_up_to_date(client, people, games, igdb):
    client.force_login(people["robin"])
    find = reverse("item_find", args=[games.pk])
    page = client.get(find, {"q": "zelda"})
    assert ">Platforms</button>" in page.text
    work = page.context["result"].candidates[0]
    page = client.get(find, {"editions": work.signed})
    assert "Pick the platform yours is for" in page.text
    wii, switch = page.context["result"].candidates
    client.post(reverse("item_quick_add", args=[games.pk]), {"candidate": switch.signed})
    item = Item.objects.get()
    assert (item.data["platform"], item.year, item.kind_value) == ("Nintendo Switch", 2018, "Nintendo Switch")
    assert "release" not in item.data

    results = client.get(find, {"q": "zelda"}).context["result"].candidates
    assert results[0].owned == item
    wii, switch = client.get(find, {"editions": work.signed}).context["result"].candidates
    assert switch.owned == item and not wii.owned

    lookup_again = lookup.again(item.source, item.source_id, "videogames")
    assert (lookup_again.year, lookup_again.data["platform"]) == (2018, "Nintendo Switch")


def test_an_id_and_secret_are_kept_together(client, people, family):
    siteconfig.save("igdb_client_id", "servers")
    siteconfig.save("igdb_client_secret", "servers-secret")
    client.force_login(people["alex"])
    url, mine = reverse("keys"), {"holder": "me", "service": "igdb"}
    assert "needs both" in client.post(url, mine | {"id": "alexs"}, follow=True).text
    assert not Connection.objects.exists()
    client.post(url, mine | {"id": "alexs", "secret": "a-long-secret-key-1234"})
    client.post(url, mine | {"id": "alexs-new", "secret": ""})
    with connections.asking_as(people["alex"]):
        assert connections.login("igdb") == ("alexs-new", "a-long-secret-key-1234")
    with connections.asking_as(people["sam"]):
        assert connections.login("igdb") == ("servers", "servers-secret")
    page = client.get(url).text
    assert "alexs-new" in page and "a-long-secret" not in page


def test_the_secret_is_never_in_what_is_logged_or_shown(igdb, caplog):
    igdb.twitch = Answer({"message": "invalid client secret"}, 400)
    result = lookup.find("videogames", "zelda")
    assert "hush" not in caplog.text + json.dumps(result.problems)


def test_how_far_someone_is_with_a_game(client, people, games):
    item = Item.objects.create(collection=games, title="Hades")
    client.force_login(people["robin"])
    page = client.get(reverse("item", args=[item.pk])).text
    assert all(words in page for words in ("Want to play", "Playing", "Played", "Gave up"))
    client.post(reverse("personal", args=[item.pk]), {"status": "reading"})
    assert item.personal.get().status == "reading"


def test_a_game_from_a_list_keeps_its_platform_when_it_is_looked_up(games, igdb):
    item = Item.objects.create(collection=games, title="Breath of the Wild", data={"platform": "Nintendo Switch"})
    item.maker = "Nintendo EPD"
    item.save()
    fill(item)
    item.refresh_from_db()
    assert (item.source_id, item.year, item.data["platform"]) == ("7346@Nintendo Switch", 2018, "Nintendo Switch")
