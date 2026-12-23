"""Search by what things hold, and statistics: right numbers, and nothing about what someone can't see."""

import re
from datetime import date
from decimal import Decimal
from urllib.parse import urlsplit

import pytest
from django.db import connection
from django.http import QueryDict
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from hoardstuff.inventory import facets, places, statistics
from hoardstuff.inventory.models import Collection, CollectionType, Item


def _titles(page) -> list[str]:
    return [item.title for item in page.context["page"]]


@pytest.fixture
def games(people):
    shelf = Collection.objects.create(
        owner=people["robin"], name="Games", type=CollectionType.objects.get(slug="board-games")
    )
    for title, least, most, minutes in (("Catan", 3, 4, 75), ("Hive", 2, 2, 20), ("Codenames", 2, 8, 15)):
        data = {"min_players": least, "max_players": most, "minutes": minutes}
        Item.objects.create(collection=shelf, title=title, data=data)
    return shelf


@pytest.fixture
def ask(client, people):
    def get(query: str, person: str = "robin", page: str = "search"):
        client.force_login(people[person])
        return client.get(f"{reverse(page)}?{query}")

    return get


def test_one_name_written_two_ways_is_one_author(ask, shelf, book):
    Item.objects.create(collection=shelf, title="The Silmarillion", maker="J.R.R. Tolkien, Christopher Tolkien")
    Item.objects.create(collection=shelf, title="Dune", maker="Frank Herbert")
    assert _titles(ask("maker=jrrtolkien")) == ["The Hobbit", "The Silmarillion"]
    assert _titles(ask("maker=christophertolkien")) == ["The Silmarillion"]
    assert facets.plain("!!!") == "!!!"


def test_two_values_mean_either_and_two_details_mean_both(ask, shelf, book):
    for title, form, subjects in (("Dune", "Paperback", ["Deserts"]), ("Emma", "Ebook", ["Love"])):
        Item.objects.create(collection=shelf, title=title, year=1965, data={"format": form, "subjects": subjects})
    assert _titles(ask("data.format=paperback&data.format=ebook")) == ["Dune", "Emma"]
    assert _titles(ask("data.format=paperback&data.subjects=love")) == []
    found = ask("data.format=paperback")
    formats = next(f for f in found.context["facets"] if f["facet"].key == "data.format")
    # The other formats still show, with what picking them would add.
    assert {choice.name: choice.total for choice in formats["first"]} == {"Ebook": 1, "Hardcover": 1, "Paperback": 1}
    assert _titles(ask("decade=1960&q=dune")) == ["Dune"]


def test_games_for_so_many_people_that_dont_take_long(ask, games):
    assert _titles(ask("players=2")) == ["Codenames", "Hive"]
    assert _titles(ask("players=4&to.data.minutes=30")) == ["Codenames"]
    assert _titles(ask("from.data.minutes=20&to.data.minutes=75")) == ["Catan", "Hive"]


def test_between_dates_and_prices(ask, shelf, book):
    book.price, book.acquired_on = Decimal("12.50"), date(2024, 5, 1)
    book.save()
    Item.objects.create(collection=shelf, title="Dune")
    assert _titles(ask("from.price=12.5")) == ["The Hobbit"]
    assert _titles(ask("to.got=2024-05-01")) == ["The Hobbit"]
    assert _titles(ask("to.got=2024-04-30")) == []


@pytest.mark.parametrize(
    "query", ["from.price=NaN", "from.got=soon", "in=x", "in=&maker=", "sort=no", "page=x", "players=a"]
)
def test_odd_addresses_dont_break_search(ask, shelf, book, query):
    assert ask(query).status_code == 200


def test_each_chip_takes_out_one_thing(ask, shelf, book):
    page = ask("q=hobbit&maker=jrrtolkien&from.year=1900&page=2")
    chips = dict(page.context["chips"])
    assert chips["Author: J. R. R. Tolkien"] == "?q=hobbit&from.year=1900"
    assert chips["Year: from 1900"] == "?q=hobbit&maker=jrrtolkien"


def test_search_shows_only_what_someone_can_see(ask, shelf, book):
    assert _titles(ask("", "sam")) == []
    page = ask(f"in={shelf.pk}&maker=jrrtolkien", "sam")
    assert _titles(page) == [] and "Tolkien" not in page.text


def test_places_show_only_to_those_who_may_know(ask, people, shelf, book):
    """Sam is a friend: the place must not show as a choice, count, or answer a guessed address."""
    book.place = places.from_text("House > Safe", people["robin"])
    book.save()
    Item.objects.create(collection=shelf, title="Dune")
    shelf.memberships.create(user=people["sam"], role="viewer")
    mine, theirs = ask(f"place={book.place_id}"), ask("", "sam")
    assert _titles(mine) == ["The Hobbit"] and "Safe" in mine.text
    assert "Safe" not in theirs.text
    assert _titles(ask(f"place={book.place_id}", "sam")) == []
    for query in ("in=all", f"in={shelf.pk}"):
        assert "Safe" not in ask(query, "sam", "statistics").text


def test_a_removed_field_is_not_searched(ask, people, shelf, book):
    book.data |= {"my-lent": "Kim"}
    book.save()
    assert "Kim" not in ask("").text


# ---- statistics


def _buy(shelf, title, price, day, **more):
    return Item.objects.create(collection=shelf, title=title, price=price, acquired_on=day, **more)


def test_what_was_paid_this_year_and_where(ask, shelf):
    today = timezone.localdate()
    _buy(shelf, "Dune", 10, today, store="Corner Books")
    _buy(shelf, "Emma", 5.5, today, store="corner books", copies=2)
    _buy(shelf, "Kim", 100, date(2001, 2, 3), store="Fair")
    _buy(shelf, "Ulysses", 7, date(2001, 2, 4), store="Fair")
    page = ask("", page="statistics")
    assert page.context["spent"] == "$15.50" and page.context["paid"] == "$122"
    assert page.context["total"] == 4 and page.context["copies"] == 5
    stores = page.context["overall"][0]
    assert [(row["total"], row["paid"]) for row in stores["rows"]] == [(2, "$15.50"), (2, "$107")]
    years = ask("by=year", page="statistics").context["chart"]["columns"]
    assert len(years) == statistics.YEARS and years[-1]["shown"] == "$15.50"


def test_every_number_leads_to_that_many_things(client, ask, people, shelf, family, games):
    """Also with a friend's things in sight, which don't count as what this person paid."""
    today = timezone.localdate()
    for n in range(6):
        _buy(shelf, f"Book {n}", 3, today, store=f"Shop {n % 2}", maker=f"Writer {n % 3}", year=1990 + n * 5)
    mine = Collection.objects.create(owner=people["sam"], name="Sam's", type=shelf.type)
    for n in range(4):
        _buy(mine, f"Sam's {n}", 8, today, store="Shop 1", maker="Writer 1", year=1950)
    for shared in (shelf, games):
        shared.memberships.create(user=people["sam"], role="viewer")
    checked = 0
    for query in ("", "in=all", f"in={shelf.pk}", f"in={mine.pk}"):
        found = ask(query, "sam", "statistics").context
        charts = [*found["overall"], *(chart for part in found["sections"] for chart in part["charts"])]
        rows = [row for chart in charts for row in chart.get("rows", ())]
        columns = [c["chart"] for c in charts if c.get("chart")] + [c for c in (found["chart"], found["got"]) if c]
        rows += [column for chart in columns for column in chart["columns"] if column["total"]]
        for row in [*rows, {"href": found["all"], "total": found["total"]}]:
            assert client.get(row["href"]).context["page"].paginator.count == row["total"], row
            checked += 1
    assert checked > 30


def test_what_friends_paid_isnt_counted(ask, people, shelf, book):
    book.price, book.store, book.acquired_on = 99, "Rare Books", timezone.localdate()
    book.save()
    shelf.memberships.create(user=people["sam"], role="viewer")
    page = ask("in=all", "sam", "statistics")
    assert page.context["total"] == 1 and page.context["priced"] == 0
    assert "Rare Books" not in page.text and "$99" not in page.text


def test_the_choices_on_the_statistics_page_stay_put(ask, people, shelf, book, family):
    """Whichever is picked, the heading and the choices are the same, and only the mark moves."""

    def look(query, person):
        text = ask(query, person, "statistics").text
        choices = re.search(r'<nav class="scopes".*?</nav>', text)[0]
        return re.search(r"<h1>.*?</h1>", text)[0], re.findall(r">([^<]+)</a>", choices), choices.count("aria-current")

    mine = Collection.objects.create(owner=people["sam"], name="Sam's", type=shelf.type)
    Item.objects.create(collection=mine, title="Dune")
    for name, others in (("alone", False), ("shared", True), ("everyone's", False), ("Robin's in it", True)):
        if name == "shared":
            shelf.memberships.create(user=people["sam"], role="viewer")
        elif name == "everyone's":
            Collection.objects.filter(pk=shelf.pk).update(joint=True)
        elif name == "Robin's in it":
            Item.objects.filter(pk=book.pk).update(owner=people["robin"])
        first = look("", "sam")
        assert first[0] == "<h1>Statistics</h1>" and first[2] == 1, name
        assert ("All you can see" in first[1]) == others and ("Everything" in first[1]) != others, name
        # With one collection there is nothing to pick.
        picks = [] if name == "alone" else [f"in={mine.pk}", f"in={shelf.pk}"] + ["in=all"] * others
        for query in picks:
            assert look(query, "sam") == first, (name, query)


def test_another_choice_keeps_the_chart_by_year(ask, shelf, book, games):
    assert f'href="?in={games.pk}&amp;by=year"' in ask("by=year", page="statistics").text
    assert f'href="?in={games.pk}"' in ask("", page="statistics").text


def test_statistics_need_access(ask, shelf, book):
    assert ask(f"in={shelf.pk}", "sam", "statistics").status_code == 404
    assert ask("in=nonsense", "sam", "statistics").status_code == 404
    assert "Nothing to count yet" in ask("", "sam", "statistics").text


@pytest.mark.parametrize(
    ("highest", "marks"),
    [
        (1, [1]),
        (7, [2, 4, 6, 8]),
        (9, [5, 10]),
        (92, [25, 50, 75, 100]),
        (Decimal("0.4"), [1]),
        (100, [25, 50, 75, 100]),
    ],
)
def test_axes_have_round_numbers(highest, marks):
    assert statistics.ticks(highest) == marks


def test_empty_decades_keep_their_place(ask, shelf):
    for year in (1931, 1935, 1962):
        Item.objects.create(collection=shelf, title=str(year), year=year)
    charts = ask("", page="statistics").context["sections"][0]["charts"]
    decades = next(chart for chart in charts if chart["key"] == "decade")["chart"]["columns"]
    assert [(c["label"], c["total"]) for c in decades] == [("1930s", 2), ("1940s", 0), ("1950s", 0), ("1960s", 1)]


@pytest.mark.parametrize("page", ["search", "statistics"])
def test_more_things_take_no_more_queries(ask, shelf, book, page):
    def queries():
        with CaptureQueriesContext(connection) as seen:
            ask("", page=page)
        return len(seen)

    queries()
    one = queries()
    for n in range(40):
        Item.objects.create(collection=shelf, title=f"Book {n}", owner=shelf.owner)
    assert queries() <= one + 1  # the page's own things, once there are any


def test_things_are_counted_as_they_are_sorted(people, shelf, book):
    for title, maker in (("A", "J.R.R. Tolkien"), ("B", "J.R.R. Tolkien, J. R. R. Tolkien"), ("C", "Ann Lee")):
        Item.objects.create(
            collection=shelf, title=title, maker=maker, year=1950, data={"subjects": ["Elves", "elves"]}
        )
    items = facets.things(shelf.items.all(), {shelf.pk: shelf}, people["robin"])
    for facet in facets.facets_of([shelf]):
        sorted_out = [(pile.key, pile.name, pile.total) for pile in facets.piles(items, facet)]
        assert sorted_out == [tuple(pile) for pile in facets.tally(items, facet)], facet.key


@pytest.mark.parametrize("page", ["home", "search", "statistics", "collection", "editions", "item"])
def test_no_query_for_things_works_out_who_may_see_them(client, people, shelf, book, family, page):
    """PostgreSQL and MariaDB read every thing on the server for one that does."""
    shelf.memberships.create(group=family, role="viewer")
    Item.objects.create(collection=shelf, title="The Hobbit", maker="J.R.R. Tolkien", data={"format": "Ebook"})
    client.force_login(people["sam"])
    address = {
        "collection": reverse("collection", args=[shelf.pk]),
        "editions": reverse("collection", args=[shelf.pk]) + "?view=editions",
        "item": reverse("item", args=[book.pk]),
    }.get(page) or reverse(page)
    with CaptureQueriesContext(connection) as seen:
        assert "The Hobbit" in client.get(address).text or page == "statistics"
    asked = [query["sql"] for query in seen if "inventory_item" in query["sql"]]
    assert asked and not [sql for sql in asked if "inventory_membership" in sql or "groups_groupmember" in sql]


def test_a_thing_links_to_others_like_it(client, people, shelf, book):
    client.force_login(people["robin"])
    page = client.get(reverse("item", args=[book.pk])).text
    link = re.search(r'href="([^"]*)">J. R. R. Tolkien<', page)[1]
    assert urlsplit(link).path == reverse("search") and QueryDict(urlsplit(link).query)["maker"] == "jrrtolkien"


def test_the_public_page_has_no_way_into_search_or_statistics(client, shelf, book):
    Collection.objects.update(public_token="open")
    for page in (reverse("public", args=["open"]), reverse("public_item", args=["open", book.pk])):
        text = client.get(page).text
        assert reverse("search") not in text and reverse("statistics") not in text


def test_editions_of_one_work_count_once(ask, shelf, book):
    Item.objects.create(collection=shelf, title="Hobbit", maker="J.R.R. Tolkien", data={"format": "Ebook"})
    Item.objects.create(collection=shelf, title="Beowulf")
    part = ask("", page="statistics").context["sections"][0]
    assert part["total"] == 3
    assert part["facts"][0] == {"label": "Different works", "says": "2"}
