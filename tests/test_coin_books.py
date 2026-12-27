"""Coin books and stamp books: which coin goes in which place, and what is missing."""

from datetime import date
from pathlib import Path
from runpy import run_path
from urllib.parse import parse_qsl, urlsplit

import pytest
from django.urls import reverse

from hoardstuff.bundles import keeping as bundles
from hoardstuff.bundles.kinds import BOOK
from hoardstuff.bundles.models import Bundle
from hoardstuff.inventory import printed_books, slots
from hoardstuff.inventory.models import Collection, CollectionType, Item


@pytest.fixture
def coins(people):
    return Collection.objects.create(owner=people["robin"], name="Coins", type=CollectionType.objects.get(slug="coins"))


@pytest.fixture
def stamps(people):
    return Collection.objects.create(
        owner=people["robin"], name="Stamps", type=CollectionType.objects.get(slug="stamps")
    )


def coin(shelf, title="Lincoln cent", year=None, mint="", variety="", value="1 cent", maker="United States", **more):
    data = {"mint_mark": mint, "variety": variety, "face_value": value} | more
    return Item.objects.create(
        collection=shelf, title=title, maker=maker, year=year, data={key: one for key, one in data.items() if one}
    )


def where(item, key="us-cent-wheat") -> list[str] | None:
    """The labels of its places in one of our books. None when it may belong there but doesn't say enough."""
    design = slots.design_of(printed_books.by_key()[key])
    places, unsure = design.places_of(slots.Facts.of(item))
    if unsure:
        return None
    return [" ".join(filter(None, (design.slots[at].label, design.slots[at].title))) for at in places]


def test_our_books_have_what_was_made():
    sizes = {}
    for book in printed_books.BOOKS:
        found = slots.design_of(book).slots
        assert len({slot.key for slot in found}) == len(found), book.key
        assert all(
            slot.beside or not slot.year or 1850 < slot.year <= printed_books.CHECKED or slot.guessed for slot in found
        )
        sizes[book.key] = sum(not slot.beside for slot in found)
    assert len(sizes) == len(printed_books.BOOKS)
    # As collectors count them.
    assert sizes["us-quarter-states"] == 112 and sizes["us-quarter-parks"] == 112
    assert sizes["us-dollar-peace"] == 24 and sizes["us-dollar-morgan"] == 95
    assert sizes["us-half-franklin"] == 35 and sizes["us-dime-mercury"] == 77
    assert sizes["us-dollar-presidents"] == 80 and sizes["us-quarter-washington"] == 146
    assert sizes["euro"] == 200


def test_a_coin_that_never_changes_gets_a_place_for_a_new_year(robin, coins, monkeypatch):
    nickel = printed_books.by_key()["us-nickel-jefferson"]
    before = slots.design_of(nickel).slots
    monkeypatch.setattr(slots.timezone, "localdate", lambda *args: date(printed_books.CHECKED + 2, 1, 1))
    new = [slot for slot in slots.design_of(nickel).slots if slot not in before]
    first = printed_books.CHECKED + 1
    assert [slot.label for slot in new] == [f"{first}-P", f"{first}-D", f"{first + 1}-P", f"{first + 1}-D"]
    assert all(slot.guessed and slot.beside for slot in new)
    # One whose design changes, or that ended, gets none.
    cents = slots.design_of(printed_books.by_key()["us-cent-shield"]).slots
    assert max(slot.year for slot in cents) == 2025

    book = bundles.start(BOOK, coins, nickel.name, {"printed": nickel.key})
    coin(coins, "Jefferson nickel", first, "D", value="5 cents")
    page = robin.get(reverse("book", args=[coins.pk, book.pk]))
    layout = page.context["laid"].layout
    assert layout.total == sum(not slot.beside for slot in before)  # not counted before someone looked it up
    assert next(s for s in layout.spots if s.slot.label == f"{first}-D").state == "here"
    assert "Newer than this book" in page.content.decode()
    listed = robin.get(reverse("book", args=[coins.pk, book.pk]), {"show": "missing"}).context["groups"]
    assert [len(spots) for _name, state, spots in listed if state == "new"] == [3]


def test_a_book_of_ones_own_can_go_on(monkeypatch):
    monkeypatch.setattr(slots.timezone, "localdate", lambda *args: date(2030, 6, 1))
    found = slots.read("2027-today P D")
    assert [slot.label for slot in found[-2:]] == ["2030-P", "2030-D"] and not any(slot.beside for slot in found)


def test_someone_is_told_to_look_up_a_new_year():
    script = run_path(str(Path(__file__).parent.parent / "scripts/check_coins.py"))
    assert not script["due"](date(2027, 2, 28), 2026)
    assert "Look up 2027:" in script["due"](date(2027, 3, 1), 2026)
    assert "2027 and 2028" in script["due"](date(2028, 5, 1), 2026)


def test_what_a_place_is_called():
    def labels(key, year):
        return [slot.label for slot in slots.design_of(printed_books.by_key()[key]).slots if slot.year == year]

    assert labels("us-cent-wheat", 1909) == ["1909 VDB", "1909-S VDB", "1909", "1909-S"]
    assert labels("us-nickel-jefferson", 1944) == ["1944-P", "1944-D", "1944-S"]  # the only ones then with a P
    assert labels("us-nickel-jefferson", 1979) == ["1979", "1979-D"]
    assert labels("us-nickel-jefferson", 1980) == ["1980-P", "1980-D"]
    assert labels("us-cent-shield", 2017) == ["2017-P", "2017-D"]


def test_each_coin_goes_in_its_own_place(coins):
    assert where(coin(coins, year=1909, mint="S", variety="V.D.B.")) == ["1909-S VDB"]
    assert where(coin(coins, year=1909, mint="S")) == ["1909-S"]
    assert where(coin(coins, year=1950, mint="Denver", value="1¢", maker="USA")) == ["1950-D"]
    assert where(coin(coins, year=1950, mint="P")) == where(coin(coins, year=1950)) == ["1950"]
    assert where(coin(coins, "1931-S Lincoln wheat cent", value="")) == ["1931-S"]  # all in its title
    assert where(coin(coins, year=1955, variety="DDO")) == ["1955 doubled die"]
    assert where(coin(coins, "Penny", 1955)) == ["1955"]
    assert where(coin(coins, year=1922, variety="No D")) == ["1922 no D"]
    assert where(coin(coins, "Lincoln cent", 1959)) == []
    assert where(coin(coins, "Penny", 1950, maker="United Kingdom", value="1 penny")) == []
    assert where(coin(coins, "Mercury dime", 1942, value="10 cents", variety="2/1"), "us-dime-mercury") == [
        "1942 2 over 1"
    ]
    assert where(coin(coins, "A note", 1950, kind="Banknote")) == []


def test_two_designs_in_one_year_are_told_apart(coins):
    morgan, peace = (coin(coins, f"{name} dollar", 1921, value="$1") for name in ("Morgan", "Peace"))
    assert where(morgan, "us-dollar-morgan") == ["1921"] and where(morgan, "us-dollar-peace") == []
    assert where(peace, "us-dollar-peace") == ["1921"] and where(peace, "us-dollar-morgan") == []
    either = coin(coins, "Silver dollar", 1921, value="1 dollar")
    assert where(either, "us-dollar-peace") is None and where(either, "us-dollar-morgan") is None
    assert where(coin(coins, "Buffalo nickel", 1913, "D", value="5 cents"), "us-nickel-buffalo") is None  # which type?
    assert where(coin(coins, "Buffalo nickel", 1913, "D", "Type II", "5 cents"), "us-nickel-buffalo") == [
        "1913-D type 2"
    ]


def test_quarters_go_by_their_design(coins):
    def quarter(title, year, mint):
        return coin(coins, title, year, mint, value="25 cents")

    assert where(quarter("Delaware", 1999, "P"), "us-quarter-states") == ["1999-P Delaware"]
    assert where(quarter("Washington quarter, Utah", 2007, "D"), "us-quarter-states") == ["2007-D Utah"]
    assert where(quarter("State quarter: Washington", 2007, "D"), "us-quarter-states") == ["2007-D Washington"]
    assert where(quarter("Quarter", 2007, "D"), "us-quarter-states") is None
    assert where(quarter("Delaware", 1999, ""), "us-quarter-states") is None  # there should be a P on it
    assert where(quarter("Tuskegee Airmen", 2021, "P"), "us-quarter-parks") == ["2021-P Tuskegee Airmen"]
    assert where(coin(coins, "Nixon dollar", 2016, "P", value="1 dollar"), "us-dollar-presidents") == [
        "2016-P Richard M. Nixon"
    ]


def test_euros_go_by_country_and_value(coins):
    euro = coin(coins, "Brandenburg Gate", 2002, "A", value="50 euro cent", maker="Deutschland")
    assert where(euro, "euro") == ["50 cents 50 cents"]
    assert where(coin(coins, "Harp", 2005, value="€2", maker="Ireland"), "euro") == ["2 euros 2 euros"]
    assert where(coin(coins, year=2005, value="2 dollars", maker="Ireland"), "euro") == []


def test_a_book_of_ones_own():
    found = slots.read("1950-1952 D, F\n\n? 1950 G mule\n1949\n1950-D")
    assert [slot.label for slot in found] == [
        "1949", "1950-D", "1950-F", "1950-G mule", "1951-D", "1951-F", "1952-D", "1952-F",
    ]  # fmt: skip
    assert [slot.label for slot in found if slot.beside] == ["1950-G mule"]
    assert len(slots.read("1-9999\n1000-2999 A B C")) <= slots.MOST
    assert [slot.number for slot in slots.read("1-3\n12a Penny Black", stamps=True)] == ["1", "2", "3", "12a"]


def test_several_years_in_one_line_are_a_place_each():
    found = slots.read("1968, 1969\n1980 S, 1981 S, D; 1982-1983\n? 1990 G, 1991 mule")
    assert [slot.label for slot in found] == [
        "1968", "1969", "1980-S", "1981-S", "1981-D", "1982", "1983", "1990-G", "1991 mule",
    ]  # fmt: skip
    assert [slot.label for slot in found if slot.beside] == ["1990-G", "1991 mule"]


def test_a_book_page(robin, coins):
    here, gone = coin(coins, year=1950, mint="D"), coin(coins, year=1951)
    Item.objects.filter(pk=gone.pk).update(gone="sold")
    coin(coins, "Cent", 1952, maker="")
    assert "1955-P" not in robin.get(reverse("book_start", args=[coins.pk])).content.decode()
    made = robin.post(reverse("book_start", args=[coins.pk]), {"printed": "us-cent-wheat"})
    robin.post(reverse("book_start", args=[coins.pk]), {"printed": "us-cent-wheat"})
    book = Bundle.objects.get()
    assert made.url == reverse("book", args=[coins.pk, book.pk])
    page = robin.get(made.url)
    layout = page.context["layout"]
    assert layout.had == 1 and layout.missing == layout.total - 1
    assert [item.title for item in page.context["laid"].unsure] == ["Cent"]
    assert here.href in page.content.decode()
    listed = robin.get(f"{made.url}?show=missing")
    assert "1909-S VDB" in listed.content.decode() and "Rare varieties and errors" in listed.content.decode()
    assert "1 of" in robin.get(f"/collections/{coins.pk}/?view=books").content.decode()


def test_an_empty_place_is_added_from(robin, coins):
    book = bundles.start(BOOK, coins, "Cents", {"printed": "us-cent-wheat"})
    layout = robin.get(reverse("book", args=[coins.pk, book.pk])).context["layout"]
    spot = next(spot for spot in layout.spots if spot.title == "1909-S VDB")
    form = robin.get(spot.add).context["form"]
    given = {field.html_name: field.value() for field in form if field.value() not in (None, "")}
    assert given["title"] == "Lincoln cent" and given["data_mint_mark"] == "S" and given["data_variety"] == "VDB"
    robin.post(spot.add, given | {"save": 1})
    layout = robin.get(reverse("book", args=[coins.pk, book.pk])).context["layout"]
    assert layout.had == 1 and layout.of("here")[0].member.title == "1909-S VDB"


@pytest.mark.parametrize("key", [book.key for book in printed_books.BOOKS])
def test_whatever_is_added_from_a_place_fills_it(robin, coins, key):
    book = bundles.start(BOOK, coins, "Any", {"printed": key})
    layout = robin.get(reverse("book", args=[coins.pk, book.pk])).context["layout"]
    design = slots.design_of(printed_books.by_key()[key])
    for at, spot in enumerate(layout.spots):
        new = dict(parse_qsl(urlsplit(spot.add).query))
        data = {name.removeprefix("data."): value for name, value in new.items() if name.startswith("data.")}
        item = Item(
            collection=coins, title=new["title"], maker=new["maker"], year=int(new.get("year", 0)) or None, data=data
        )
        assert design.places_of(slots.Facts.of(item)) == ([at], False), spot.title


def test_leaving_a_place_out(robin, coins, people):
    book = bundles.start(BOOK, coins, "Pennies", {"lines": "1950-1953"})
    count = reverse("book_count", args=[coins.pk, book.pk])
    key = slots.design(book).slots[0].key
    robin.post(count, {"leave": key})
    robin.post(count, {"leave": "nothing like it"})
    page = robin.get(reverse("book", args=[coins.pk, book.pk]))
    assert page.context["layout"].total == 3
    book.refresh_from_db()
    assert book.data["left_out"] == [key]
    robin.post(count, {"again": key})
    book.refresh_from_db()
    assert "left_out" not in book.data


def test_stamps(robin, stamps):
    form = {"name": "Early ones", "maker": "United Kingdom", "lines": "1-3\n1840 Penny Black"}
    made = robin.post(reverse("book_new", args=[stamps.pk]), form)
    Item.objects.create(collection=stamps, title="Penny Red", maker="UK", data={"catalogue_number": "Michel 3"})
    Item.objects.create(collection=stamps, title="Penny Black", maker="UK", year=1840)
    Item.objects.create(collection=stamps, title="Something else", maker="UK", year=1840)
    page = robin.get(made.url)
    assert [spot.member.title for spot in page.context["layout"].of("here")] == ["3", "Penny Black"]
    assert not page.context["laid"].unsure
    edit = reverse("book_edit", args=[stamps.pk, Bundle.objects.get().pk])
    assert robin.post(edit, form | {"lines": " "}).status_code == 200
    robin.post(edit, form | {"lines": "3"})
    assert robin.get(made.url).context["layout"].total == 1
    robin.post(reverse("book_delete", args=[stamps.pk, Bundle.objects.get().pk]))
    assert not Bundle.objects.exists() and stamps.items.count() == 3


def test_starting_a_stamp_book_speaks_of_stamps(robin, stamps):
    assert "coins" not in robin.get(reverse("book_start", args=[stamps.pk])).text.split("<main")[1]


def test_who_may_do_what(client, coins, people, shelf):
    book = bundles.start(BOOK, coins, "Pennies", {"lines": "1950-1953"})
    client.force_login(people["sam"])
    page = reverse("book", args=[coins.pk, book.pk])
    assert client.get(page).status_code == 404
    share = coins.memberships.create(user=people["sam"], role="viewer")
    seen = client.get(page)
    assert seen.status_code == 200 and "Add it" not in seen.content.decode()
    assert client.post(reverse("book_count", args=[coins.pk, book.pk]), {"leave": "x"}).status_code == 403
    share.role = "member"
    share.save()
    assert "Add it" in client.get(page).content.decode()
    for name, args in (("book_start", []), ("book_new", []), ("book_edit", [book.pk]), ("book_delete", [book.pk])):
        assert client.post(reverse(name, args=[coins.pk, *args])).status_code == 403
    client.force_login(people["robin"])
    assert client.get(reverse("book_start", args=[shelf.pk])).status_code == 404  # nobody has a coin book of novels
    assert client.get(f"/collections/{shelf.pk}/?view=books").context["view"] == "shelf"


def test_books_stay_off_the_public_page(client, coins):
    bundles.start(BOOK, coins, "Pennies I am after", {"lines": "1950-1953"})
    coin(coins, year=1950)
    Collection.objects.filter(pk=coins.pk).update(public_token="look")
    page = client.get("/shared/look/?view=books")
    assert page.context["view"] == "album" and "Pennies I am after" not in page.content.decode()


def test_a_coin_elsewhere_counts_only_when_it_is_ones_own(client, coins, people):
    book = bundles.start(BOOK, coins, "Pennies", {"lines": "1950-1953"})
    other = Collection.objects.create(owner=people["robin"], name="Doubles", type=coins.type)
    coin(other, year=1950)
    sams = Collection.objects.create(owner=people["sam"], name="Sam's", type=coins.type)
    sams.memberships.create(user=people["robin"], role="viewer")
    coin(sams, year=1951)
    client.force_login(people["robin"])
    layout = client.get(reverse("book", args=[coins.pk, book.pk])).context["layout"]
    assert [spot.state for spot in layout.spots] == ["elsewhere", "missing", "missing", "missing"]
    assert layout.spots[1].others


# ---- finding them


def _titles(page) -> set[str]:
    return {item.dated for item in page.context["page"]}


def test_a_collection_is_narrowed_by_year_mint_and_variety(robin, coins):
    for year, mint, variety in ((1909, "S", "VDB"), (1909, "", "vdb"), (1909, "S", ""), (1955, "", "Doubled die")):
        coin(coins, year=year, mint=mint, variety=variety)
    page = f"/collections/{coins.pk}/"
    picks = {pick.name: pick for pick in robin.get(page).context["picks"]}
    assert [key for key, _name in picks["year"].options] == ["1909", "1955"]
    assert [key for key, _name in picks["data.variety"].options] == ["_any", "doubleddie", "vdb"]
    assert _titles(robin.get(f"{page}?year=1955")) == {"1955"}
    assert _titles(robin.get(f"{page}?data.mint_mark=s&data.variety=vdb")) == {"1909-S"}
    assert len(robin.get(f"{page}?data.variety=_any").context["page"].object_list) == 3
    assert len(robin.get(f"{page}?data.variety=nonsense&year=x").context["page"].object_list) == 4
    more = robin.get(f"{page}?year=1909&data.mint_mark=s").context["several"]
    assert _titles(robin.get(f"/search/?{more}")) == {"1909-S"}


def test_narrowing_finds_a_coin_in_a_set(robin, coins):
    whole = coin(coins, "Proof set", 1990, value="")
    inside = coin(coins, year=1990, mint="S")
    Item.objects.filter(pk=inside.pk).update(box=whole)
    page = f"/collections/{coins.pk}/"
    assert len(robin.get(page).context["page"].object_list) == 1
    assert ("s", "S") in robin.get(page).context["picks"][1].options
    assert _titles(robin.get(f"{page}?data.mint_mark=s")) == {"1990-S"}


def test_a_search_finds_a_coin_as_collectors_write_it(robin, coins):
    coin(coins, year=1909, mint="S", variety="VDB")
    coin(coins, year=1909, mint="D")
    assert _titles(robin.get("/search/?q=1909-S")) == {"1909-S"}
    assert _titles(robin.get(f"/collections/{coins.pk}/?q=1909-s+vdb")) == {"1909-S"}
    assert "data.variety" in robin.get("/search/").content.decode()  # though only one thing has any
