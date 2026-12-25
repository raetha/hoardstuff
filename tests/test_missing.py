"""What is missing from sets of cards, runs of comics, LEGO themes and an artist's albums, which people only see when
they ask. The sources' answers are cut down to what is read from them."""

import json
import re

import pytest
from django.urls import reverse
from django.utils import timezone

from hoardstuff import connections, lookup
from hoardstuff.connections.models import Connection
from hoardstuff.inventory import series
from hoardstuff.inventory.models import Collection, CollectionType, Item, Series
from hoardstuff.lookup import Candidate, Member, WholeSeries
from hoardstuff.lookup.http import SourceError
from hoardstuff.plugins import SignInNeeded, beyond
from hoardstuff.plugins.included.metron import Metron

from .conftest import Answer
from .test_lego_and_cards import BOLT, BOLT_2010, MAGICIAN, cards, lego  # noqa: F401

pytestmark = pytest.mark.django_db


def of_type(person, slug):
    return Collection.objects.create(name=slug, type=CollectionType.objects.get(slug=slug), owner=person)


def put(shelf, title, **more):
    return Item.objects.create(collection=shelf, title=title, **more)


def thing(title, **more):
    return Candidate(**{"title": title, "source": "", **more})


def laid_out(person, shelf, key, by=""):
    shelf = Collection.objects.with_people().get(pk=shelf.pk)
    return series.lay_out(person, shelf, [key], by=by)[key]


def states(layout) -> dict:
    return {spot.title: spot.state for spot in layout.spots}


# ---- which thing is which


def found_in(whole, mine) -> str | None:
    return next((whole.members[at].source_id for at in whole.matches([mine])), None)


@pytest.mark.parametrize(
    ("mine", "expected"),
    [
        ({"title": "Forest", "series_number": "247"}, "b"),
        ({"title": "Forest", "series_number": "247/249"}, "b"),
        ({"title": "Forest", "series_number": "999"}, None),
        ({"title": "Forest"}, None),  # there are two
        ({"title": "Elsewhere", "series_number": "tg12"}, "d"),
        ({"title": "Baneslayer Angel"}, "c"),
        ({"title": "Forest", "series_number": "246", "source": "scryfall", "source_id": "b"}, "b"),
        ({"title": "Baneslayer Angel", "series_number": "4", "series": "Magic 2011"}, None),
    ],
)
def test_a_card_is_known_by_its_number_before_its_name(mine, expected):
    members = [
        Member("Forest", "a", "246"), Member("Forest", "b", "247"), Member("Baneslayer Angel", "c", "4"),
        Member("Gallery", "d", "TG12"),
    ]  # fmt: skip
    whole = WholeSeries("Magic 2010", members, source="scryfall", kind="cards").tidy()
    assert [m.source_id for m in whole.members] == ["c", "a", "b", "d"]
    assert found_in(whole, thing(**{"series": "Magic 2010", **mine})) == expected


def test_a_yugioh_card_in_another_language_is_the_same_place():
    whole = WholeSeries("Legend", [Member("Dark Magician", "x", "LOB-005")], source="ygoprodeck", kind="cards")
    assert found_in(whole, thing("Magicien Sombre", series="Legend", series_number="LOB-FR005")) == "x"
    assert found_in(whole, thing("Magicien Sombre", series="Legend", series_number="LOB-FR006")) is None
    # The first ones in Europe had an order of their own.
    assert found_in(whole, thing("Dark Magician", series="Legend", series_number="LOB-E003")) == "x"
    assert found_in(whole, thing("Something else", series="Legend", series_number="LOB-E005")) is None


def test_the_first_book_of_a_run_isnt_its_first_issue():
    whole = WholeSeries("Saga (2012)", [Member("Saga #1", "7", "1")], source="metron", kind="comics")
    assert found_in(whole, thing("Saga #1", series="Saga (2012)", series_number="1")) == "7"
    book = thing("Saga Vol. 1", series="Saga (2012)", series_number="1", data={"format": "Paperback"})
    assert found_in(whole, book) is None


@pytest.mark.parametrize(
    ("mine", "expected"),
    [
        ({"title": "Falcon", "data": {"set_number": "7965"}}, "7965-1"),
        ({"title": "Falcon", "data": {"set_number": "7965-1"}}, "7965-1"),
        ({"title": "Falcon", "data": {"set_number": "7965-2"}}, None),
        ({"title": "Millennium Falcon"}, None),
        ({"title": "Titanic"}, "10294-1"),
    ],
)
def test_a_lego_set_is_known_by_its_number(mine, expected):
    members = [
        Member("Millennium Falcon", "75192-1", "75192"), Member("Millennium Falcon", "7965-1", "7965"),
        Member("Titanic", "10294-1", "10294"),
    ]  # fmt: skip
    assert found_in(WholeSeries("X", members, source="rebrickable", kind="lego", by="maker"), thing(**mine)) == expected


def test_an_album_is_known_by_its_title_in_every_edition():
    members = [Member("Weezer", "blue", date="1994"), Member("Weezer", "green", date="2001"), Member("Pinkerton", "p")]
    whole = WholeSeries("Weezer", members, source="musicbrainz", kind="music", by="maker")
    assert found_in(whole, thing("Weezer", year=2002)) == "green"
    release = thing("Pinkerton (Deluxe Edition)", source="musicbrainz", source_id="some-release", year=2010)
    assert found_in(whole, release) == "p"
    assert found_in(whole, thing("Maladroit")) is None


@pytest.mark.parametrize(
    ("number", "printed", "expected"),
    [("4", 102, False), ("103", 102, True), ("TG12", 102, True), ("TG12", None, False)],
)
def test_what_is_past_the_size_of_a_set(number, printed, expected):
    assert beyond(number, printed) is expected


# ---- the sources


def test_scryfall_lists_a_set(cards):  # noqa: F811
    del cards.answers["unique=prints"]
    angel = BOLT_2010 | {"id": "aaaa-3", "name": "Serra Angel", "collector_number": "260"}
    cards.answers |= {
        "scryfall.com/sets": {"data": [{"code": "m10", "name": "Magic 2010", "printed_size": 249}]},
        "order=set": {"data": [angel, BOLT_2010], "has_more": False},
    }
    whole = lookup.whole_series("Magic 2010", [thing("Forest", maker="Magic: The Gathering", series="Magic 2010",
                                                     series_number="146")], "cards")  # fmt: skip
    assert [(m.title, m.number, m.beside) for m in whole.members] == [
        ("Lightning Bolt", "146", False), ("Serra Angel", "260", True),
    ]  # fmt: skip
    assert (whole.source, whole.source_url) == ("scryfall", "https://scryfall.com/sets/m10")
    assert not any("tcgdex" in str(asked) or "ygoprodeck" in str(asked) for asked in cards.asked)


def test_tcgdex_lists_a_set(cards):  # noqa: F811
    cards.answers["tcgdex.net/v2/en/sets/base1"]["cardCount"] = {"official": 102, "total": 102}
    mine = thing("Charizard", maker="Pokemon", series="Base Set", series_number="4")
    whole = lookup.whole_series("Base Set", [mine], "cards")
    assert [(m.title, m.source_id, m.date) for m in whole.members] == [("Charizard", "base1-4", "1999-01-09")]
    assert whole.source == "tcgdex"


def test_ygoprodeck_lists_a_set_with_each_card_once(cards):  # noqa: F811
    name = "Legend of Blue Eyes White Dragon"
    twice = MAGICIAN["data"][0]
    twice = twice | {
        "card_sets": [
            *twice["card_sets"],
            *(
                twice["card_sets"][0] | {"set_code": code, "set_rarity": "Common"}
                for code in ("LOB-005", "LOB-EN005", "LOB-E003")
            ),
        ]
    }
    cards.answers["ygoprodeck.com/api/v7/cardinfo"] = {"data": [twice]}
    mine = thing("Dark Magician", maker="Yu-Gi-Oh!", series=name, series_number="LOB-EN005")
    whole = lookup.whole_series(name, [mine], "cards")
    assert [(m.title, m.number, m.year) for m in whole.members] == [("Dark Magician", "LOB-005", 2002)]


def test_rebrickable_lists_a_theme_with_what_is_in_it(lego):  # noqa: F811
    mine = thing("Millennium Falcon", maker="Star Wars", data={"set_number": "75192"})
    whole = lookup.whole_series("Star Wars", [mine], "lego", "maker")
    assert [(m.number, m.part, m.beside) for m in whole.members] == [
        ("7965", "", False), ("75192", "Ultimate Collector Series", False), ("5005747", "", True),
    ]  # fmt: skip
    within = lookup.whole_series("Ultimate Collector Series", [mine], "lego", "maker")
    assert [m.number for m in within.members] == ["75192"]


def metron_issue(number, pk):
    return {
        "id": pk, "number": str(number), "cover_date": f"2012-{number:02}-01", "image": "https://static.example/c.jpg",
        "series": {"id": 5, "name": "Saga", "year_began": 2012, "volume": 1}, "issue": f"Saga (2012) #{number}",
    }  # fmt: skip


def test_metron_lists_the_issues_of_a_run_and_not_the_books(web, monkeypatch):
    monkeypatch.setattr(Metron, "lookup_login", classmethod(lambda cls: ("", "t")))
    web.answers |= {
        "/series/5/issue_list": {"results": [metron_issue(n, 100 + n) for n in (2, 1, 3)], "next": None},
        "/api/series/?": {"results": [
            {"id": 6, "series": "Saga (2012)", "year_began": 2012, "issue_count": 11,
             "series_type": {"name": "Trade Paperback"}},
            {"id": 5, "series": "Saga (2012)", "year_began": 2012, "issue_count": 3,
             "series_type": {"name": "Ongoing Series"}},
            {"id": 9, "series": "Saga of the Swamp Thing (2012)", "year_began": 2012, "issue_count": 90},
        ]},
        "/api/issue/101": metron_issue(1, 101),
    }  # fmt: skip
    mine = thing("Saga #1", series="Saga (2012)", series_number="1")
    whole = lookup.whole_series("Saga (2012)", [mine], "comics")
    assert [(m.title, m.source_id, m.date) for m in whole.members][0] == ("Saga #1", "101", "2012-01-01")
    assert len(whole.members) == 3
    del web.answers["/api/series/?"]
    lookup.http.cache.clear()
    mine = thing("Saga #1", series="Saga (2012)", source="metron", source_id="101@7596060")
    assert len(lookup.whole_series("Saga (2012)", [mine], "comics").members) == 3


def answer_musicbrainz(web):
    def group(pk, title, date, *more, primary="Album"):
        return {
            "id": pk, "title": title, "first-release-date": date, "primary-type": primary, "secondary-types": more,
        }  # fmt: skip

    web.answers |= {
        "/ws/2/artist": {"artists": [{"id": "other", "name": "Nirvana"}, {"id": "nirvana", "name": "Nirvana"},
                                     {"id": "x", "name": "Nirvana UK"}]},
        "artist=other": {"release-group-count": 1, "release-groups": [group("o", "All of Us", "1968")]},
        "artist=nirvana": {"release-group-count": 4, "release-groups": [
            group("n", "Nevermind", "1991-09-24"), group("b", "Bleach", "1989-06-15"),
            group("u", "MTV Unplugged", "1994", "Live"), group("h", "Hormoaning", "1992", primary="EP"),
        ]},
    }  # fmt: skip


def test_musicbrainz_lists_the_albums_of_the_right_artist(web):
    answer_musicbrainz(web)
    whole = lookup.whole_series("Nirvana (2)", [thing("Nevermind", maker="Nirvana (2)")], "music", "maker")
    assert [(m.title, m.beside, m.part) for m in whole.members] == [
        ("Bleach", False, ""), ("Nevermind", False, ""), ("Hormoaning", True, "EP"), ("MTV Unplugged", True, "Live"),
    ]  # fmt: skip
    assert whole.source_url == "https://musicbrainz.org/artist/nirvana"


HARDCOVER_BOOKS = [
    # position, title, how many people have it, and whether it is several books in one
    (1, "Der Magier der Erdsee", 3, False), (1, "A Wizard of Earthsea", 900, False),
    (1.5, "The Word of Unbinding", 20, False), (2, "The Tombs of Atuan", 500, False),
    (None, "Companion", 5, False), (1, "The Earthsea Quartet", 950, True),
]  # fmt: skip


def link_hardcover(person):
    connections.models.Connection.objects.create(user=person, service="hardcover", secret="t")


def test_hardcover_lists_books_for_who_linked_it(web, people, monkeypatch):
    from hoardstuff.plugins.included import hardcover

    listed = [
        {"position": place, "compilation": several, "book": {
            "id": n, "title": title, "slug": f"b{n}", "release_date": None, "release_year": 1970, "users_count": users,
            "canonical_id": None, "image": None, "contributions": [{"author": {"name": "Ursula K. Le Guin"}}],
        }}
        for n, (place, title, users, several) in enumerate(HARDCOVER_BOOKS)
    ]  # fmt: skip
    asked = []

    def answer(account, query, **variables):
        asked.append(account.secret)
        if query == hardcover.SERIES:
            return {"series": [{"id": 1, "name": "Earthsea Cycle", "slug": "earthsea"}]}
        return {"book_series": listed}

    monkeypatch.setattr(hardcover, "_ask", answer)
    link_hardcover(people["robin"])
    mine = [thing("A Wizard of Earthsea", maker="Ursula K. Le Guin")]
    with connections.asking_as(people["robin"]):
        whole = lookup.whole_series("Earthsea", mine, "books")
    assert whole.source == "hardcover" and asked == ["t", "t"]
    assert [(m.title, m.number, m.beside) for m in whole.members] == [
        ("A Wizard of Earthsea", "1", False), ("The Tombs of Atuan", "2", False),
        ("Companion", "", True), ("The Word of Unbinding", "1.5", True),
    ]  # fmt: skip
    with connections.asking_as(people["sam"]):
        web.answers["wikidata.org"] = {"query": {"search": []}}
        assert lookup.whole_series("Earthsea", mine, "books") is None
    assert asked == ["t", "t"]


def test_hardcover_that_wants_a_new_sign_in_leaves_it_to_others(web, people, monkeypatch):
    from hoardstuff.plugins.included import hardcover

    def refuse(*_asked, **_more):
        raise SignInNeeded("Link it again")

    monkeypatch.setattr(hardcover, "_ask", refuse)
    link_hardcover(people["robin"])
    web.answers["wikidata.org"] = {"query": {"search": []}}
    with connections.asking_as(people["robin"]):
        assert lookup.whole_series("Earthsea", [thing("Tehanu")], "books") is None


# ---- only for who asks


SET = [{"title": f"Card {n}", "number": str(n), "source_id": f"c{n}", "date": "1999"} for n in range(1, 6)]


@pytest.fixture
def binder(people):
    shelf = of_type(people["robin"], "card-games")
    for number in ("1", "2", "4"):
        put(shelf, f"Card {number}", series="Jungle", series_number=number, maker="Pokémon")
    shelf.series.create(series_key="jungle", name="Jungle", source="tcgdex", members=SET, checked_at=timezone.now())
    return shelf


@pytest.mark.parametrize("listed", [True, False])
def test_nothing_is_missing_while_someone_looks_through_their_cards(client, people, binder, listed):
    if not listed:
        binder.series.all().delete()  # the numbers alone would tell of a gap too
    client.force_login(people["robin"])
    page = client.get(reverse("collection", args=[binder.pk]), {"view": "series"}).text
    assert "Card 4" in page and "Missing:" not in page and not re.search(r"\d missing", page)
    thing_page = client.get(binder.items.get(title="Card 1").href).text
    assert "Card 2" in thing_page and "Missing:" not in thing_page
    for text in (page, thing_page):
        assert f'{reverse("series", args=[binder.pk])}?series=jungle"' in text
    assert reverse("missing", args=[binder.pk]) in page
    asked = client.get(reverse("series", args=[binder.pk]), {"series": "jungle"}).text
    assert "3 of 5, 2 missing" in asked if listed else "3 of 4, 1 missing" in asked


def test_the_public_page_has_no_way_to_what_is_missing(client, binder):
    binder.public_token = "t"
    binder.save()
    for view in ("series", "covers"):
        assert "missing" not in client.get(reverse("public", args=["t"]), {"view": view}).text.lower()
    one = client.get(reverse("public_item", args=["t", binder.items.first().pk])).text
    assert "missing" not in one.lower()


def test_the_page_lists_the_sets_and_what_is_known_of_each(client, people, binder):
    put(binder, "Pikachu", series="Base Set", series_number="58", maker="Pokémon")
    client.force_login(people["robin"])
    address = reverse("missing", args=[binder.pk])
    page = client.get(address).text
    assert "3 of 5, 2 missing" in page and page.count('name="look"') == 1  # only for the one nobody asked about
    assert page.index("Base Set") < page.index("Jungle")
    binder.memberships.create(user=people["sam"])
    client.force_login(people["sam"])
    page = client.get(address).text
    assert "3 of 5, 2 missing" in page and 'name="look"' not in page


def test_only_kinds_that_keep_quiet_have_the_page(client, people, shelf):
    client.force_login(people["robin"])
    put(shelf, "Dune", series="Dune")
    assert client.get(reverse("missing", args=[shelf.pk])).status_code == 404
    assert reverse("missing", args=[shelf.pk]) not in client.get(reverse("collection", args=[shelf.pk])).text
    for slug in ("comics", "lego", "music", "sports-cards"):
        page = client.get(reverse("missing", args=[of_type(people["robin"], slug).pk]))
        assert page.status_code == 200 and "Nothing here says its" in page.text


def test_a_run_of_comics_says_which_key_it_needs(client, people):
    comics = of_type(people["robin"], "comics")
    for number in "12":
        put(comics, f"Saga #{number}", series="Saga (2012)", series_number=number)
    comics.memberships.create(user=people["sam"])
    addresses = [
        reverse("missing", args=[comics.pk]),
        reverse("series", args=[comics.pk]) + "?series=saga+(2012)",
    ]
    client.force_login(people["robin"])
    for address in addresses:
        assert "comes from Metron" in client.get(address).text
    page = client.get(addresses[1]).text
    assert "nothing is missing between these" in page and "Give things their number" not in page
    put(comics, "Saga special", series="Saga (2012)")
    assert "Give things their number" in client.get(addresses[1]).text
    client.force_login(people["sam"])
    assert "Metron" not in client.get(addresses[0]).text.split("<main")[1].split("</main")[0]
    client.force_login(people["robin"])
    Connection.objects.create(service="metron", user=people["robin"], secret="token")
    page = client.get(addresses[0]).text
    assert "comes from Metron" not in page and 'name="look"' in page


def test_the_page_asks_as_much_for_many_sets_as_for_one(client, asks, people, binder):
    client.force_login(people["robin"])
    address = reverse("missing", args=[binder.pk])
    asks(client, address)
    one = asks(client, address)
    for n in range(20):
        put(binder, "Card", series=f"Set {n}", series_number="3", maker="Pokémon")
    assert asks(client, address) == one


def test_quiet_kinds_are_only_looked_up_when_someone_asks(client, web, people, lego):  # noqa: F811
    answer_musicbrainz(web)
    sets, music = of_type(people["robin"], "lego"), of_type(people["robin"], "music")
    put(sets, "Millennium Falcon", maker="Star Wars", data={"set_number": "75192"})
    put(music, "Nevermind", maker="Nirvana")
    put(of_type(people["robin"], "card-games"), "Charizard", series="Base Set", series_number="4", maker="Pokémon")
    series.look_up_series()
    assert not web.asked and not Series.objects.exists()

    client.force_login(people["robin"])
    for shelf, key, text in ((sets, "star wars", "1 of 2, 1 missing"), (music, "nirvana", "1 of 2, 1 missing")):
        address = reverse("series_change", args=[shelf.pk])
        answer = client.post(address, {"series": key, "by": "maker", "look": "1"}, follow=True)
        assert text in answer.text and "Not counted" in answer.text
        assert shelf.series.get().by == "maker"
    # From then on it is kept fresh, until nothing by them is left.
    Series.objects.update(checked_at=None)
    sets.items.all().delete()
    series.look_up_series()
    assert (
        [row.name for row in Series.objects.exclude(checked_at=None)]
        == ["Nirvana"]
        == [row.name for row in Series.objects.all()]
    )


def test_a_maker_is_one_however_the_name_is_written(client, people):
    music = of_type(people["robin"], "music")
    for title, maker in (("Help!", "The Beatles"), ("Revolver", "beatles"), ("Hits", "Various Artists")):
        put(music, title, maker=maker)
    client.force_login(people["robin"])
    page = client.get(reverse("missing", args=[music.pk])).text
    assert "2 albums" in page and "Various" not in page
    music.series.create(
        series_key="beatles", by="maker", name="The Beatles", source="musicbrainz", checked_at=timezone.now(),
        members=[{"title": "Help!", "date": "1965"}, {"title": "Revolver", "date": "1966"}, {"title": "Let It Be"}],
    )  # fmt: skip
    assert states(laid_out(people["robin"], music, "beatles", "maker")) == {
        "Help!": "here", "Revolver": "here", "Let It Be": "missing",
    }  # fmt: skip
    page = client.get(music.items.get(title="Hits").href).text
    assert "See what&#x27;s missing" not in page and "See what's missing" not in page


def test_an_artist_and_a_series_of_one_name_are_two_lists(client, people):
    music = of_type(people["robin"], "music")
    put(music, "One", maker="Now", series="Now", series_number="1")
    put(music, "Three", maker="Now", series="Now", series_number="3")
    client.force_login(people["robin"])
    change = reverse("series_change", args=[music.pk])
    music.series.create(series_key="now", by="maker", name="Now", source="x", members=[{"title": "Two", "date": "1"}])
    client.post(change, {"series": "now", "leave": "#2"})
    client.post(change, {"series": "now", "by": "maker", "leave": "two"})
    assert {row.by: row.left_out for row in music.series.all()} == {"": ["#2"], "maker": ["two"]}


def test_a_large_theme_goes_by_the_page_and_by_subtheme(client, people):
    sets = of_type(people["robin"], "lego")
    put(sets, "Mine", maker="Star Wars", data={"set_number": "1", "subtheme": "Small"})
    members = [
        {"title": f"Set {n}", "number": str(n), "source_id": f"{n}-1", "date": "2001", "part": ("Small", "Big")[n % 2]}
        for n in range(1, 151)
    ]  # fmt: skip
    sets.series.create(
        series_key="star wars", by="maker", name="Star Wars", source="rebrickable", members=members,
        checked_at=timezone.now(),
    )  # fmt: skip
    client.force_login(people["robin"])
    asked, address = {"series": "star wars", "by": "maker"}, reverse("series", args=[sets.pk])
    page = client.get(address, asked).text
    assert "1 of 150, 149 missing" in page and page.count('name="leave"') == 60 and "Page 1 of 3" in page
    assert client.get(address, asked | {"page": 3}).text.count('name="leave"') == 29
    page = client.get(address, asked | {"part": "Small"}).text
    assert "0 of 75, 75 missing" in page and "Big (75)" in page
    answer = client.post(
        reverse("series_change", args=[sets.pk]), asked | {"leave": "2-1", "part": "Small", "page": "2"}
    )
    assert "part=Small" in answer["Location"] and "page=2" in answer["Location"]


@pytest.mark.parametrize(
    ("slug", "mine", "by", "listed", "expected"),
    [
        ("lego", {"maker": "Icons", "data": {"set_number": "1"}}, "maker",
         {"title": "Titanic", "number": "10294", "source_id": "10294-1"}, "number=10294#"),
        ("comics", {"series": "Saga (2012)", "series_number": "1"}, "",
         {"title": "Saga #2", "number": "2", "source_id": "2"}, "title=Saga+%282012%29&amp;number=2#"),
        ("card-games", {"series": "Jungle", "series_number": "1", "maker": "Pokémon"}, "",
         {"title": "Eevee", "number": "51", "source_id": "j51"}, "title=Eevee&amp;publisher=Jungle&amp;number=51#"),
        ("music", {"maker": "Björk"}, "maker", {"title": "Post"}, "title=Post&amp;maker=Bj%C3%B6rk#"),
    ],
)  # fmt: skip
def test_what_is_missing_is_searched_for_by_what_finds_it(client, people, slug, mine, by, listed, expected):
    shelf = of_type(people["robin"], slug)
    item = put(shelf, "Mine", **mine)
    key = series.key_of(item, by)
    shelf.series.create(series_key=key, by=by, name="x", source="x", members=[listed], checked_at=timezone.now())
    client.force_login(people["robin"])
    page = client.get(reverse("series", args=[shelf.pk]), {"series": key, "by": by}).text
    assert f"{reverse('item_find', args=[shelf.pk])}?{expected}results" in page


def test_a_plugin_that_can_only_list_series_isnt_asked_for_an_artist(web):
    with pytest.raises(SourceError):
        web.answers["musicbrainz.org"] = Answer(b"", 500)
        lookup.whole_series("Björk", [thing("Post")], "music", "maker")
    assert json.dumps([str(asked) for asked in web.asked]).count("wikidata") == 0
