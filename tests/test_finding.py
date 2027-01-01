"""Search by what things hold, and statistics: right numbers, and nothing about what someone can't see."""

import re
from datetime import date
from decimal import Decimal
from functools import partial
from urllib.parse import urlsplit

import pytest
from django.db import connection
from django.http import QueryDict
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from hoardstuff.inventory import facets, places, statistics, things
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lending.models import Loan
from hoardstuff.tracking.models import Personal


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
def test_more_things_take_no_more_queries(client, asks, people, shelf, book, page):
    client.force_login(people["robin"])
    queries = partial(asks, client, reverse(page))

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
    items = things.seen_by(people["robin"]).things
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


def test_what_lego_statistics_count(ask, people):
    shelf = Collection.objects.create(
        owner=people["robin"], name="Bricks", type=CollectionType.objects.get(slug="lego")
    )
    for title, theme, year, pieces, copies, price in (
        ("Falcon", "Star Wars", 2017, 7500, 1, 750), ("X-wing", "Star Wars", 2021, 500, 2, 50),
        ("Orchid", "Icons", 2022, 600, 1, None), ("Bus", "City", 2022, 99, 1, None),
    ):  # fmt: skip
        Item.objects.create(
            collection=shelf, title=title, maker=theme, year=year, copies=copies, price=price,
            data={"pieces": pieces, "minifigs": 2, "subtheme": f"{theme} things"},
        )  # fmt: skip
    part = ask("", page="statistics").context["sections"][0]
    facts = {fact["label"]: fact["says"] for fact in part["facts"]}
    assert facts["Pieces in all"] == "9,199" and facts["Minifigures in all"] == "10"  # both X-wings count
    assert facts["The largest"] == "7,500 pieces" and facts["Paid per piece"] == "$0.09"  # 800 for 8,500
    charts = {chart["label"]: chart for chart in part["charts"]}
    # A theme with one set counts too.
    assert [(row["name"], row["total"]) for row in charts["Theme"]["rows"]] == [
        ("Star Wars", 2), ("City", 1), ("Icons", 1),
    ]  # fmt: skip
    assert [row["total"] for row in charts["Pieces in each theme"]["rows"]] == ["8,500", "600", "99"]
    assert len(charts["Subtheme"]["rows"]) == 3 and "Decade" not in charts
    for label, totals in (("Size, in pieces", [1, 0, 0, 2, 0, 0, 1]), ("Came out in", [1, 0, 0, 0, 1, 2])):
        columns = charts[label]["chart"]["columns"]
        assert [column["total"] for column in columns] == totals
        for column in columns:  # each leads to the sets it counted
            assert len(_titles(ask(urlsplit(column["href"]).query))) == column["total"]


def test_a_type_of_ones_own_gets_the_sums_it_has_details_for(ask, people):
    pens = CollectionType.objects.create(
        slug="notes", name="Notebooks", noun="notebook", shape="book", created_by=people["robin"],
        fields=[{"key": "pages", "label": "Pages", "kind": "number"}],
    )  # fmt: skip
    shelf = Collection.objects.create(owner=people["robin"], name="Notes", type=pens)
    for title, pages in (("Blue", 100), ("Red", 80)):
        Item.objects.create(collection=shelf, title=title, data={"pages": pages}, copies=2)
    facts = {fact["label"]: fact["says"] for fact in ask("", page="statistics").context["sections"][0]["facts"]}
    assert facts["Pages in all"] == "180" and facts["The longest"] == "100 pages"  # a copy isn't read twice


def test_each_game_adds_its_own_charts(ask, people):
    cards, magic = CollectionType.objects.get(slug="card-games"), "Magic: The Gathering"
    shelf = Collection.objects.create(owner=people["robin"], name="Binder", type=cards)
    for game, colors, count in ((magic, ["Red"], 3), (magic, ["Blue"], 2), ("Pokémon", [], 2)):
        for n in range(count):
            Item.objects.create(
                collection=shelf, title=f"{colors}{n}", maker=game, series=f"{game} 1", data={"colors": colors}
            )
    parts = ask("", page="statistics").context["sections"]
    assert [part.get("name") for part in parts] == [None, magic]  # Pokémon has nothing to compare
    colors = parts[1]["charts"][0]
    assert parts[1]["total"] == 5
    assert [(row["name"], row["total"]) for row in colors["rows"]] == [("Red", 3), ("Blue", 2)]
    assert len(_titles(ask(urlsplit(parts[1]["href"]).query))) == 5
    assert len(_titles(ask(urlsplit(colors["rows"][0]["href"]).query))) == 3
    Item.objects.filter(collection=shelf, maker="Pokémon").delete()
    assert len(ask("", page="statistics").context["sections"]) == 1


# ---- how far someone is, and picking one


def _say(person, item, status="", rating=None, **more):
    return Personal.objects.create(user=person, item=item, status=status, rating=rating, **more)


@pytest.fixture
def some(people, shelf):
    """Makes books of Robin's by title."""

    def make(*titles, **more):
        return [Item.objects.create(collection=shelf, title=title, maker="Ann Lee", **more) for title in titles]

    return make


def test_unread_is_what_nobody_said_they_read(ask, people, shelf, some):
    new, wanted, again, reading, read, stopped = some("New", "Wanted", "Again", "Reading", "Read", "Stopped")
    robin = people["robin"]
    _say(robin, wanted, "wanted")
    _say(robin, again, "wanted", times=1)
    _say(robin, reading, "reading")
    _say(robin, read, reads=[{"finished": "2024-01-02"}])
    _say(robin, stopped, "stopped")
    assert _titles(ask("far=new")) == ["New", "Wanted"]
    assert _titles(ask("far=wanted")) == ["Again", "Wanted"]
    assert _titles(ask("far=read")) == ["Again", "Read"]
    assert _titles(ask("far=reading&far=stopped")) == ["Reading", "Stopped"]
    choices = next(f for f in ask("").context["facets"] if f["facet"].key == "far")["first"]
    assert {c.key: c.name for c in choices}["new"] == "Unread"


def test_ratings_narrow_and_sort(ask, people, some):
    for item, rating in zip(some("A", "B", "C", "D"), ("4.5", "3", "0.5", None), strict=True):
        _say(people["robin"], item, rating=rating and Decimal(rating))
    assert _titles(ask("stars=4")) == ["A"] and _titles(ask("stars=0")) == ["C"]
    assert _titles(ask("from.rating=3")) == ["A", "B"]
    assert _titles(ask("sort=rating")) == ["A", "B", "C", "D"]


def test_nobody_learns_what_someone_else_read_or_thinks(ask, people, shelf, some):
    one, _ = some("One", "Two")
    shelf.memberships.create(user=people["sam"], role="viewer")
    _say(people["robin"], one, "read", 5)
    page = ask("", "sam")
    assert not {"far", "stars"} & {f["facet"].key for f in page.context["facets"]}
    assert _titles(ask("far=read", "sam")) == [] and _titles(ask("from.rating=1", "sam")) == []
    charts = ask("in=all", "sam", "statistics").context["sections"][0]["charts"]
    assert not {"far", "stars"} & {chart["key"] for chart in charts}
    assert ask(f"in={shelf.pk}&far=read", "sam", "pick").context["thing"] is None


def test_another_edition_is_read_but_not_another_part(ask, people, shelf, some):
    paper = Item.objects.create(collection=shelf, title="Emma", maker="Jane Austen", data={"format": "Paperback"})
    Item.objects.create(collection=shelf, title="Emma", maker="Jane Austen", data={"format": "Ebook"})
    first = Item.objects.create(collection=shelf, title="Saga", maker="Ann Lee", series_number="1")
    second = Item.objects.create(collection=shelf, title="Saga", maker="Ann Lee", series_number="2")
    for item in (paper, first):
        _say(people["robin"], item, "read")
    assert _titles(ask("far=read&q=emma")) == ["Emma", "Emma"]
    assert [item.pk for item in ask("far=new").context["page"]] == [second.pk]
    # Also when the search leaves out the edition that was read.
    assert _titles(ask("far=read&q=ebook")) == ["Emma"]


def test_another_season_is_still_unwatched(ask, people):
    kind = CollectionType.objects.get(slug="dvds")
    films = Collection.objects.create(owner=people["robin"], name="Films", type=kind)
    one, two = (
        Item.objects.create(collection=films, title="Lost", maker="J. Abrams", data={"seasons": [n]}) for n in "12"
    )
    _say(people["robin"], one, "read")
    assert [item.pk for item in ask("far=new").context["page"]] == [two.pk]


def test_a_box_goes_by_what_is_in_it(ask, people, shelf, some):
    (box,) = some("The box")
    some("Inside", box=box)
    some("Apart")
    assert _titles(ask("far=new")) == ["Apart", "Inside"]
    _say(people["robin"], box, "read")
    assert _titles(ask("far=read")) == ["The box", "Inside"]


def test_words_fit_the_types_in_view(ask, people, shelf, games, some):
    _say(people["robin"], games.items.get(title="Catan"), "read")
    _say(people["robin"], some("One", "Two")[0], "read")

    def called(query):
        facet = next(f for f in ask(query).context["facets"] if f["facet"].key == "far")
        return {choice.key: choice.name for choice in facet["first"]}

    assert called("") == {"new": "Not started", "read": "Finished"}
    assert called(f"in={games.pk}") == {"new": "Unplayed", "read": "Played"}
    assert called("type=books") == {"new": "Unread", "read": "Read"}


def test_statistics_count_how_far_and_lead_there(client, ask, people, some):
    robin = people["robin"]
    read, liked, *_ = some("One", "Two", "Three", "Four")
    _say(robin, read, "read", 3)
    _say(robin, liked, "read", 5)
    charts = {c["key"]: c for c in ask("", page="statistics").context["sections"][0]["charts"]}
    assert {row["name"]: row["total"] for row in charts["far"]["rows"]} == {"Unread": 2, "Read": 2}
    stars = charts["stars"]["chart"]["columns"]
    assert [(c["label"], c["total"]) for c in stars] == [("3", 1), ("4", 0), ("5", 1)]
    for row in [*charts["far"]["rows"], *stars]:
        assert client.get(row["href"]).context["page"].paginator.count == row["total"]


def _picked(ask, client, query, times):
    """Follows "Another one" and says which came by."""
    page = client.get(ask(query, page="pick").url)
    found = [page.context["thing"].title]
    for _ in range(times - 1):
        page = client.get(reverse("pick") + page.context["another"], follow=True)
        found.append(page.context["thing"].title)
    return found


def test_picking_shows_everything_before_it_repeats(ask, client, some):
    some(*"ABCDE")
    found = _picked(ask, client, "q=ann", 11)
    assert set(found[:5]) == set("ABCDE") and all(a != b for a, b in zip(found, found[1:], strict=False))


def test_a_pick_stays_when_the_page_loads_again(ask, some):
    items = some(*"ABCDE")
    for _ in range(5):
        assert ask(f"it={items[2].pk}", page="pick").context["thing"] == items[2]


def test_picking_starts_a_series_at_the_first_unread_part(ask, client, people, some):
    one, two, three = (some(f"Part {n}", series="Parts", series_number=str(n))[0] for n in (1, 2, 3))
    _say(people["robin"], one, "read")
    assert ask("far=new", page="pick").url.endswith(f"it={two.pk}")
    _say(people["robin"], two, "reading")
    assert ask("far=new", page="pick").url.endswith(f"it={three.pk}")


def test_picking_leaves_out_what_is_lent_and_boxes(ask, client, people, some):
    out, box = some("Out", "Box")
    (inside,) = some("Inside", box=box)
    Loan.objects.create(item=out, name="Jo", lent_on=date(2024, 1, 1))
    assert ask("", page="pick").url.endswith(f"it={inside.pk}")
    # Unless that is all there is.
    assert ask("q=out", page="pick").url.endswith(f"it={out.pk}")
    assert ask("box=set", page="pick").url.endswith(f"it={box.pk}")


def test_who_borrowed_it_can_get_it_picked(ask, people, shelf, some):
    out, other = some("Out", "Other")
    shelf.memberships.create(user=people["sam"], role="viewer")
    Loan.objects.create(item=out, borrower=people["sam"], lent_on=date(2024, 1, 1))
    assert ask(f"seen={other.pk}", "sam", "pick").url.endswith(f"it={out.pk}")
    assert ask(f"seen={other.pk}", page="pick").url.endswith(f"it={other.pk}")


def test_a_pick_tells_a_friend_no_more_than_the_thing_does(ask, people, shelf, book):
    book.place, book.notes, book.store = places.from_text("House > Safe", people["robin"]), "A gift", "Fair"
    book.save()
    assert ask(f"it={book.pk}", "sam", "pick").context["thing"] is None
    shelf.memberships.create(user=people["sam"], role="viewer")
    page = ask(f"it={book.pk}", "sam", "pick")
    assert page.context["thing"] == book and "The Hobbit" in page.text
    assert not [word for word in ("Safe", "A gift", "Fair") if word in page.text]
    assert "Safe" in ask(f"it={book.pk}", page="pick").text


def test_the_unread_choice_stays_put(ask, people, some):
    one, two = some("One", "Two")
    assert not ask(f"it={one.pk}", page="pick").context["offers_new"]  # everything is
    _say(people["robin"], one, "read")
    for query in (f"it={one.pk}", f"far=new&it={two.pk}"):
        page = ask(query, page="pick")
        assert page.context["offers_new"] and page.context["chips"] == []


@pytest.mark.parametrize("query", ["it=x", "seen=x&seen=", "it=999999", "far=nonsense", "sort=no&page=x", "in=x"])
def test_odd_addresses_dont_break_picking(ask, shelf, book, query):
    assert ask(query, page="pick").status_code in (200, 302)


def test_the_buttons_stay_when_only_one_thing_is_left(ask, client, people, some):
    one, two = some("One", "Two")
    _say(people["robin"], one, "read")
    text = ask(f"far=new&it={two.pk}", page="pick").text
    assert "Another one</button>" in text and ">Anything</a>" in text


def test_a_public_collection_has_no_way_into_picking(client, shelf, book):
    Collection.objects.update(public_token="open")
    assert reverse("pick") not in client.get(reverse("public", args=["open"])).text


# ---- more of the same name


@pytest.fixture
def star_wars(people, shelf):
    """LEGO sets, books and a film."""
    made = {}
    for slug, rows in {
        "lego": [("X-Wing", {"maker": "Star Wars"}), ("Fire Station", {"maker": "City"})],
        "dvds": [("Star Wars: A New Hope", {}), ("Star Warsaw", {}), ("Sin City", {})],
        "card-games": [("Pikachu", {"maker": "Pokémon"})],
    }.items():
        kind = CollectionType.objects.get(slug=slug)
        made[slug] = Collection.objects.create(owner=people["robin"], name=f"Robin's {slug}", type=kind)
        for title, more in rows:
            Item.objects.create(collection=made[slug], title=title, **more)
    Item.objects.create(collection=shelf, title="Heir to the Empire", series="Star Wars: Thrawn")
    Item.objects.create(collection=shelf, title="City of Glass")
    return made


def _more(page) -> list[str]:
    found = page.context["namesakes"]
    return [item.title for item in found.items] if found else []


def _matching(page) -> dict[str, list[str]]:
    """What is on the page of everything that matches, by type, in its order."""
    return {group.kind.name: [item.title for item in group.items] for group in page.context["groups"]}


def test_a_theme_shows_what_else_has_its_name(ask, star_wars):
    page = ask("maker=starwars")
    assert _titles(page) == ["X-Wing"]
    assert sorted(_more(page)) == ["Heir to the Empire", "Star Wars: A New Hope"]
    assert "More of Star Wars" in page.text
    everything = ask(urlsplit(page.context["namesakes"].href).query, page="matching")
    assert _matching(everything) == {
        "Books": ["Heir to the Empire"], "LEGO sets": ["X-Wing"], "DVDs & Blu-rays": ["Star Wars: A New Hope"]
    }  # fmt: skip
    # A single word is in too many titles, unless they begin with it.
    assert _more(ask("maker=city")) == ["City of Glass"]
    # With anything else picked too, or by someone who can't see them, there is nothing more to say.
    assert _more(ask("maker=starwars&q=wing")) == []
    assert _more(ask("maker=starwars", "sam")) == []


def test_an_author_is_not_what_a_thing_is_about(ask, star_wars, shelf):
    Item.objects.create(collection=shelf, title="Emma", maker="Jane Austen")
    Item.objects.create(collection=star_wars["dvds"], title="Miss Austen Regrets: Jane Austen in love")
    page = ask("maker=janeausten")
    assert _titles(page) == ["Emma"] and _more(page) == []


def test_a_series_shows_it_on_each_of_its_pages(client, people, star_wars, shelf):
    client.force_login(people["robin"])
    films = star_wars["dvds"]
    Item.objects.create(collection=films, title="Ewoks", series="Star Wars")
    for page in (reverse("collection", args=[films.pk]), reverse("series", args=[films.pk])):
        assert sorted(_more(client.get(f"{page}?series=star wars"))) == ["Heir to the Empire", "X-Wing"], page
    assert _more(client.get(reverse("collection", args=[films.pk]))) == []
    films.public_token = "look"
    films.save()
    client.logout()
    page = client.get("/shared/look/?series=star wars")
    assert "Ewoks" in page.text and "X-Wing" not in page.text and "Heir" not in page.text
