"""What is missing from a series. The sources' answers are cut down to what is read from them."""

import json
from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from hoardstuff import lookup, siteconfig
from hoardstuff.inventory import removing, series
from hoardstuff.inventory.models import Collection, CollectionType, Item, Series
from hoardstuff.lookup import Candidate, Member, WholeSeries
from hoardstuff.lookup.http import SourceError

from .conftest import Answer

pytestmark = pytest.mark.django_db

EARTHSEA = [
    {"title": "A Wizard of Earthsea", "number": "1", "date": "1968", "maker": "Ursula K. Le Guin", "source_id": "Q1"},
    {"title": "The Tombs of Atuan", "number": "2", "date": "1971", "maker": "Ursula K. Le Guin", "source_id": "Q2"},
    {"title": "The Farthest Shore", "number": "3", "date": "1972", "maker": "Ursula K. Le Guin", "source_id": "Q3"},
    {"title": "Tehanu", "number": "4", "date": "1990", "maker": "Ursula K. Le Guin", "source_id": "Q4"},
]


def put(shelf, title, **more):
    return Item.objects.create(collection=shelf, title=title, **{"maker": "Ursula K. Le Guin", **more})


@pytest.fixture
def earthsea(shelf):
    """Robin has the first one."""
    put(shelf, "A Wizard of Earthsea", series="Earthsea")
    return shelf.series.create(
        series_key="earthsea", name="Earthsea", source="wikidata", members=EARTHSEA, checked_at=timezone.now()
    )


def laid_out(person, shelf, key="earthsea"):
    shelf = Collection.objects.with_people().get(pk=shelf.pk)
    return series.lay_out(person, shelf, [key])[key]


def states(layout) -> dict:
    return {spot.title: spot.state for spot in layout.spots}


def thing(title, **more):
    return Candidate(**{"title": title, "source": "", **more})


# ---- which thing is which


@pytest.mark.parametrize(
    ("mine", "listed"),
    [
        ("Guards! Guards!", "Guards! Guards!"),
        ("Small Gods: A Discworld Novel", "Small Gods"),
        ("Small Gods (Discworld, #13)", "Small Gods"),
        ("Discworld: Small Gods", "Small Gods"),
        ("The Colour of Magic", "Colour of Magic"),
        ("Pyramids", None),
        ("Small Gods of War", None),
    ],
)
def test_titles_are_matched_through_what_shops_add(mine, listed):
    whole = WholeSeries("Discworld", [Member("Guards! Guards!"), Member("Small Gods"), Member("Colour of Magic")])
    found = whole.matches([thing(mine, series="Discworld")])
    assert [whole.members[at].title for at in found] == ([listed] if listed else [])


def test_a_remake_isnt_the_film_it_remakes():
    whole = WholeSeries("Halloween", [Member("Halloween", date="1978-10-25"), Member("Halloween", date="2018-10-19")])
    assert list(whole.matches([thing("Halloween", year=2018)])) == [1]
    assert not whole.matches([thing("Halloween", year=2007)])
    whole = WholeSeries("Halloween", [Member("Halloween", "movie/1", date="1978")], source="tmdb")
    assert not whole.matches([thing("Halloween", year=1978, source="tmdb", source_id="movie/2", series="Halloween")])


def test_another_book_of_that_title_doesnt_count():
    whole = WholeSeries("Hyperion Cantos", [Member("Endymion", maker="Dan Simmons")])
    assert not whole.matches([thing("Endymion", maker="John Keats")])
    assert whole.matches([thing("Endymion", maker="Simmons, Dan; Dan Simmons")])


def test_a_translation_is_known_by_its_number():
    whole = WholeSeries("Earthsea", [Member(**member) for member in EARTHSEA])
    assert list(whole.matches([thing("Die Gräber von Atuan", series="Earthsea", series_number="2")])) == [1]
    assert not whole.matches([thing("Die Gräber von Atuan", series="Something else", series_number="2")])


def test_a_cards_number_is_more_than_its_digits():
    whole = WholeSeries("Crown Zenith", [Member("Elsa", number="12"), Member("Elsa's Pikachu", number="TG12")])
    assert list(whole.matches([thing("Pikachu", series="Crown Zenith", series_number="tg12")])) == [1]


def test_what_has_no_number_among_the_numbered_stands_beside_it():
    whole = WholeSeries("X", [Member("Map"), Member("Two", number="2"), Member("One", number="1"), Member("One")])
    assert [(m.title, m.beside) for m in whole.tidy().members] == [("One", False), ("Two", False), ("Map", True)]


@pytest.mark.parametrize(
    ("numbers", "expected"),
    [
        (["1", "Book 2", "5"], [1, 2, 3, 4, 5]),
        (["3"], [1, 2, 3]),
        (["300", "302"], [300, 301, 302]),
        (["1.5", ""], None),
        (["1", "2000"], None),
        (["LOB-005"], None),
    ],
)
def test_numbers_tell_what_lies_between(numbers, expected):
    whole = lookup.numbers_between("X", numbers)
    assert (whole and [int(m.number) for m in whole.members]) == expected


# ---- the sources


def test_tmdb_lists_the_films_of_a_collection(web):
    siteconfig.save("tmdb_key", "k")
    web.answers["/3/movie/620"] = {"id": 620, "belongs_to_collection": {"id": 2980, "name": "Ghostbusters Collection"}}
    web.answers["/3/collection/2980"] = {
        "id": 2980, "name": "Ghostbusters Collection", "parts": [
            {"id": 2978, "title": "Ghostbusters II", "release_date": "1989-06-16", "poster_path": "/two.jpg"},
            {"id": 620, "title": "Ghostbusters", "release_date": "1984-06-08"},
            {"id": 9, "title": "Ghostbusters 9", "release_date": ""},
        ],
    }  # fmt: skip
    mine = thing("Ghostbusters", year=1984, source="tmdb", source_id="movie/620")
    whole = lookup.whole_series("Ghostbusters", [mine], "screen")
    assert [(m.title, m.source_id, m.coming) for m in whole.members] == [
        ("Ghostbusters", "movie/620", False), ("Ghostbusters II", "movie/2978", False),
        ("Ghostbusters 9", "movie/9", True),
    ]  # fmt: skip
    assert whole.source == "tmdb" and whole.members[1].cover_url.endswith("/two.jpg")


def wikidata_book(q, title, number):
    claim = {"mainsnak": {"datavalue": {"value": {"id": "Q100"}}}, "qualifiers": {}}
    if number:
        claim["qualifiers"]["P1545"] = [{"datavalue": {"value": number}}]
    claims = {"P179": [claim], "P50": [{"mainsnak": {"datavalue": {"value": {"id": "Q42"}}}}]}
    return {"id": q, "labels": {"en": {"value": title}}, "claims": claims}


def answer_wikidata(web, name="Earthsea Cycle"):
    web.answers["haswbstatement%3AP179%3DQ100"] = {"query": {"search": [{"title": "Q1"}, {"title": "Q2"}]}}
    web.answers["list=search"] = {"query": {"search": [{"title": "Q1"}]}}
    books = {"Q1": wikidata_book("Q1", "A Wizard of Earthsea", "1"), "Q2": wikidata_book("Q2", "Tehanu", "4")}
    web.answers["ids=Q1%7CQ2"] = {"entities": books}
    web.answers["ids=Q100"] = {"entities": {"Q100": {"labels": {"en": {"value": name}}}}}
    web.answers["ids=Q42"] = {"entities": {"Q42": {"labels": {"en": {"value": "Ursula K. Le Guin"}}}}}
    web.answers["ids=Q1&"] = {"entities": {"Q1": books["Q1"]}}


def test_wikidata_lists_books_though_it_isnt_asked_for_editions(web):
    answer_wikidata(web)
    whole = lookup.whole_series("Earthsea", [thing("A Wizard of Earthsea", maker="Ursula K. Le Guin")], "books")
    assert [(m.title, m.number, m.maker) for m in whole.members] == [
        ("A Wizard of Earthsea", "1", "Ursula K. Le Guin"), ("Tehanu", "4", "Ursula K. Le Guin"),
    ]  # fmt: skip
    assert "wikidata" not in [plugin.key for plugin in lookup._sources("search", "books")]


def test_films_that_only_name_their_franchise_are_found_too(web):
    answer_wikidata(web, name="Earthsea")
    for work in web.answers["ids=Q1%7CQ2"]["entities"].values():
        work["claims"]["P8345"] = [{"mainsnak": claim["mainsnak"]} for claim in work["claims"].pop("P179")]
    whole = lookup.whole_series("Earthsea", [thing("Tehanu", series="Earthsea")], "screen")
    assert [(m.title, m.number) for m in whole.members] == [("A Wizard of Earthsea", ""), ("Tehanu", "")]
    assert any("P8345%3DQ100" in str(asked) for asked in web.asked)


def test_of_two_series_with_one_name_the_one_with_their_things_is_taken(web):
    answer_wikidata(web)
    book = web.answers["ids=Q1&"]["entities"]["Q1"]
    other = {"mainsnak": {"datavalue": {"value": {"id": "Q99"}}}}
    book["claims"]["P179"].insert(0, other)
    web.answers["ids=Q100%7CQ99"] = {
        "entities": {q: {"labels": {"en": {"value": "Earthsea"}}} for q in ("Q100", "Q99")}
    }
    empty = {"haswbstatement%3AP179%3DQ99": {"query": {"search": []}}}
    known = dict(web.answers)
    web.answers.clear()
    web.answers.update(empty | known)
    whole = lookup.whole_series("Earthsea", [thing("Tehanu", series="Earthsea")], "books")
    assert whole.source_id == "Q100" and len(whole.members) == 2


def test_a_series_of_another_name_isnt_taken(web):
    answer_wikidata(web, name="Hainish Cycle")
    mine = [thing("A Wizard of Earthsea", maker="Ursula K. Le Guin")]
    assert lookup.whole_series("Earthsea", mine, "books") is None


def test_a_list_without_any_of_their_things_is_another_series(web):
    answer_wikidata(web)
    assert lookup.whole_series("Earthsea", [thing("Earthsea", maker="Someone Else")], "books") is None


def test_igdb_lists_whole_games_and_not_what_is_added_to_them(monkeypatch):
    from hoardstuff.plugins.included.igdb import Igdb

    asked = []

    def games(fields, query):
        asked.append(query)
        if "where id" in query:
            return [{"id": 1, "name": "Portal", "collections": [{"id": 7, "name": "Portal"}]}]
        kinds = [(1, "Portal", "Main Game"), (2, "Portal 2", "Main Game"), (3, "Extra levels", "DLC")]
        return [
            {"id": n, "name": name, "game_type": {"type": kind}, "first_release_date": 1191974400}
            for n, name, kind in kinds
        ]

    monkeypatch.setattr(Igdb, "_games", games)
    monkeypatch.setattr(Igdb, "ready", lambda self: True)
    whole = lookup.whole_series(
        "Portal", [thing("Portal", source="igdb", source_id="1@Windows", year=2007)], "videogames"
    )
    assert [m.title for m in whole.members] == ["Portal", "Portal 2"] and whole.members[0].date == "2007-10-10"
    assert asked[0] == "where id = (1);" and "collections = (7)" in asked[1]


# ---- laid out beside what someone has


def test_what_is_missing_stands_between_what_is_there(client, people, shelf, earthsea):
    put(shelf, "Tehanu", series="Earthsea")
    layout = laid_out(people["robin"], shelf)
    assert states(layout) == {
        "A Wizard of Earthsea": "here", "The Tombs of Atuan": "missing", "The Farthest Shore": "missing",
        "Tehanu": "here",
    }  # fmt: skip
    assert (layout.had, layout.total, layout.missing) == (2, 4, 2)
    assert [spot.title for spot in layout.on_shelf(shelf)] == list(states(layout))
    client.force_login(people["robin"])
    page = client.get(reverse("collection", args=[shelf.pk]), {"view": "series"}).text
    assert "2 of 4, 2 missing" in page and page.index("Missing: The Tombs of Atuan") < page.index(">Tehanu<")


def test_many_missing_in_a_row_are_one_gap(people, shelf, earthsea):
    row = laid_out(people["robin"], shelf).on_shelf(shelf)
    assert [thing.title for thing in row] == ["A Wizard of Earthsea", "3 missing"]


def test_something_that_doesnt_name_its_series_counts(people, shelf, earthsea):
    put(shelf, "Tehanu")
    assert states(laid_out(people["robin"], shelf))["Tehanu"] == "here"


def test_something_the_source_doesnt_know_keeps_its_place(people, shelf, earthsea):
    put(shelf, "The Word of Unbinding", series="Earthsea", series_number="0.5")
    put(shelf, "Firelight", series="Earthsea", year=2018)
    titles = list(states(laid_out(people["robin"], shelf)))
    assert titles[0] == "The Word of Unbinding" and titles[-1] == "Firelight"


def test_something_not_out_yet_isnt_missing(people, shelf, earthsea):
    earthsea.members = [*EARTHSEA, {"title": "Later", "number": "5", "date": "2999-01-01"}]
    earthsea.save()
    layout = laid_out(people["robin"], shelf)
    assert states(layout)["Later"] == "coming" and layout.total == 4


def test_your_other_collection_counts_and_a_friends_doesnt(people, shelf, earthsea):
    kind = shelf.type
    attic = Collection.objects.create(owner=people["robin"], name="Attic", type=kind)
    put(attic, "Tehanu", series="Earthsea")
    sams = Collection.objects.create(owner=people["sam"], name="Sam's", type=kind)
    put(sams, "The Tombs of Atuan", series="Earthsea")
    hidden = states(laid_out(people["robin"], shelf))
    assert hidden["Tehanu"] == "elsewhere" and hidden["The Tombs of Atuan"] == "missing"
    assert not any(spot.others for spot in laid_out(people["robin"], shelf).of("missing"))  # Sam didn't share it
    sams.memberships.create(user=people["robin"])
    [atuan] = [s for s in laid_out(people["robin"], shelf).of("missing") if s.others]
    assert atuan.others[0].collection == sams


def test_someone_who_only_looks_sees_what_the_owner_lacks(client, people, shelf, earthsea):
    shelf.memberships.create(user=people["sam"])
    mine = Collection.objects.create(owner=people["sam"], name="Sam's", type=shelf.type)
    put(mine, "Tehanu", series="Earthsea")
    assert states(laid_out(people["sam"], shelf))["Tehanu"] == "missing"
    client.force_login(people["sam"])
    page = client.get(reverse("series", args=[shelf.pk]), {"series": "earthsea"}).text
    assert "You have it" in page and "Leave it out" not in page and "Add it" not in page


def test_numbers_are_used_where_no_source_can_be(client, people):
    kind = CollectionType.objects.create(slug="mags", name="Magazines", noun="magazine", created_by=people["robin"])
    mags = Collection.objects.create(owner=people["robin"], name="Mags", type=kind)
    for number in ("1", "2", "4"):
        put(mags, f"Issue {number}", series="Byte", series_number=number, maker="McGraw-Hill")
    client.force_login(people["robin"])
    page = client.get(reverse("series", args=[mags.pk]), {"series": "byte"}).text
    assert "3 of 4, 1 missing" in page and "Number 3" in page and "Look it up" not in page
    form = client.get(reverse("item_new", args=[mags.pk]), {"series": "Byte", "series_number": "3"}).context["form"]
    assert (form.instance.series, form.instance.series_number) == ("Byte", "3")
    assert "series=Byte&amp;series_number=3" in page


# ---- the page


def test_leaving_out_and_counting_again(client, people, shelf, earthsea):
    client.force_login(people["robin"])
    address = reverse("series_change", args=[shelf.pk])
    client.post(address, {"series": "earthsea", "leave": "Q3"})
    client.post(address, {"series": "earthsea", "leave": "made up"})
    earthsea.refresh_from_db()
    assert earthsea.left_out == ["Q3"]
    layout = laid_out(people["robin"], shelf)
    assert states(layout)["The Farthest Shore"] == "left" and layout.total == 3
    client.post(address, {"series": "earthsea", "count": "Q3"})
    assert laid_out(people["robin"], shelf).total == 4
    client.post(address, {"series": "earthsea", "off": "1"})
    assert not laid_out(people["robin"], shelf).total
    client.post(address, {"series": "earthsea", "on": "1"})
    assert laid_out(people["robin"], shelf).total == 4


def test_only_who_adds_may_change_it_and_only_who_sees_it_may_look(client, people, shelf, earthsea):
    client.force_login(people["sam"])
    page, change = (reverse(name, args=[shelf.pk]) for name in ("series", "series_change"))
    assert client.get(page, {"series": "earthsea"}).status_code == 404
    assert client.post(change, {"series": "earthsea", "off": "1"}).status_code == 404
    shelf.memberships.create(user=people["sam"])
    assert client.get(page, {"series": "earthsea"}).status_code == 200
    assert client.post(change, {"series": "earthsea", "off": "1"}).status_code == 403


def test_the_public_page_doesnt_say_what_is_missing(client, shelf, earthsea):
    shelf.public_token = "t"
    shelf.save()
    page = client.get(reverse("public", args=["t"]), {"view": "series"}).text
    assert "A Wizard of Earthsea" in page and "issing" not in page and reverse("series", args=[shelf.pk]) not in page


def test_a_filter_hides_the_gaps(client, people, shelf, earthsea):
    client.force_login(people["robin"])
    page = client.get(reverse("collection", args=[shelf.pk]), {"view": "series", "q": "wizard"}).text
    assert "A Wizard of Earthsea" in page and "issing" not in page


def test_a_series_nobody_has_isnt_there(client, people, shelf):
    client.force_login(people["robin"])
    for key in ("", "earthsea"):
        assert client.get(reverse("series", args=[shelf.pk]), {"series": key}).status_code == 404
        answer = client.post(reverse("series_change", args=[shelf.pk]), {"series": key, "off": "1"})
        assert answer.status_code == 404
    assert not Series.objects.exists()


def test_adding_starts_with_what_is_known(client, people, shelf, earthsea):
    client.force_login(people["robin"])
    page = client.get(reverse("series", args=[shelf.pk]), {"series": "earthsea"}).text
    assert f"{reverse('item_find', args=[shelf.pk])}?title=Tehanu&amp;maker=Ursula+K.+Le+Guin#results" in page
    wish = f"{reverse('wish_start')}?title=Tehanu&amp;maker=Ursula+K.+Le+Guin&amp;year=1990&amp;type={shelf.type.slug}"
    assert wish in page and client.get(wish.replace("&amp;", "&"), follow=True).status_code == 200


def test_the_series_view_asks_as_much_for_many_series_as_for_one(client, people, shelf, earthsea):
    client.force_login(people["robin"])

    def queries():
        with CaptureQueriesContext(connection) as seen:
            assert client.get(reverse("collection", args=[shelf.pk]), {"view": "series"}).status_code == 200
        return len(seen)

    queries()
    one = queries()
    for n in range(20):
        put(shelf, f"Book {n}", series=f"Series {n}", series_number="3")
    assert queries() == one


# ---- keeping it fresh


def test_new_series_are_looked_up_by_themselves(web, people, shelf):
    answer_wikidata(web)
    put(shelf, "A Wizard of Earthsea", series="Earthsea")
    series.look_up_series()
    row = shelf.series.get()
    assert (row.source, [m["title"] for m in row.members]) == ("wikidata", ["A Wizard of Earthsea", "Tehanu"])
    asked = len(web.asked)
    series.look_up_series()
    assert len(web.asked) == asked  # not again until it is old
    Series.objects.update(checked_at=timezone.now() - timedelta(days=31), left_out=["Q2"])
    lookup.http.cache.clear()
    series.look_up_series()
    row.refresh_from_db()
    assert len(web.asked) > asked and row.left_out == ["Q2"]


def test_nothing_is_asked_when_refreshing_is_off(web, shelf):
    siteconfig.save("refresh_days", "0")
    put(shelf, "A Wizard of Earthsea", series="Earthsea")
    series.look_up_series()
    assert not web.asked and not Series.objects.exists()


def test_a_source_that_fails_is_asked_tomorrow_and_what_it_said_stays(client, web, people, shelf, earthsea):
    web.answers["wikidata.org"] = Answer(b"", 500)
    client.force_login(people["robin"])
    answer = client.post(reverse("series_change", args=[shelf.pk]), {"series": "earthsea", "look": "1"}, follow=True)
    assert "Wikidata answered with an error (500)" in answer.text
    earthsea.refresh_from_db()
    assert earthsea.members == EARTHSEA and earthsea.retry_at > timezone.now()
    Series.objects.update(checked_at=None)
    asked = len(web.asked)
    series.look_up_series()
    assert len(web.asked) == asked


def test_a_series_that_is_gone_is_forgotten(shelf, earthsea):
    shelf.items.all().delete()
    series.look_up_series()
    assert not Series.objects.exists()


def test_a_plugin_with_a_mistake_doesnt_break_the_page(monkeypatch, shelf):
    from hoardstuff.plugins.included.wikidata import Wikidata

    monkeypatch.setattr(Wikidata, "whole_series", lambda *_: json.loads("{"))
    with pytest.raises(SourceError, match="can't be read"):
        lookup.whole_series("Earthsea", [thing("Tehanu")], "books")


# ---- comics, cards and boxes


def of_type(person, slug):
    return Collection.objects.create(name=slug, type=CollectionType.objects.get(slug=slug), owner=person)


def test_two_runs_of_a_comic_are_two_series(people):
    comics = of_type(people["robin"], "comics")
    for number in ("1", "3"):
        put(comics, f"Ms. Marvel #{number}", series="Ms. Marvel (2014)", series_number=number)
    put(comics, "Ms. Marvel #2", series="Ms. Marvel (2016)", series_number="2")
    assert states(laid_out(people["robin"], comics, "ms. marvel (2014)"))["Number 2"] == "missing"
    comics.series.create(
        series_key="ms. marvel (2014)", name="Ms. Marvel (2014)", source="metron", checked_at=timezone.now(),
        members=[{"title": f"Ms. Marvel #{n}", "number": str(n), "date": "2014"} for n in (1, 2, 3)],
    )  # fmt: skip
    assert states(laid_out(people["robin"], comics, "ms. marvel (2014)"))["Ms. Marvel #2"] == "missing"


def test_a_few_cards_dont_make_a_set_full_of_gaps(client, people):
    cards = of_type(people["robin"], "card-games")
    for number in ("1", "2", "8"):
        put(cards, f"Card {number}", series="Alpha", series_number=number)
    assert laid_out(people["robin"], cards, "alpha").total == 0
    client.force_login(people["robin"])
    page = client.get(reverse("series", args=[cards.pk]), {"series": "alpha"}).text
    assert "once you have at least half of the numbers" in page
    put(cards, "Card 4", series="Alpha", series_number="4")
    layout = laid_out(people["robin"], cards, "alpha")
    assert (layout.had, layout.total) == (4, 8)


def test_what_is_in_a_box_counts_and_what_is_in_the_bin_doesnt(people, shelf, earthsea):
    box = put(shelf, "The Earthsea Quartet")
    inside = put(shelf, "Tehanu", box=box)
    assert states(laid_out(people["robin"], shelf))["Tehanu"] == "here"
    removing.put_in_bin(inside, by=people["robin"])
    assert states(laid_out(people["robin"], shelf))["Tehanu"] == "missing"
