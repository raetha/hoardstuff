"""What things are worth: whose word counts, who may know it, when services are asked, and the insurance report.

The services' answers follow their documentation. None of them has been asked for real."""

import json
from datetime import date, timedelta
from decimal import Decimal
from functools import partial

import pytest
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from hoardstuff import jobs, kept
from hoardstuff.connections.models import Connection
from hoardstuff.inventory import copies, private, rates, removing, values
from hoardstuff.inventory.models import Collection, CollectionType, Item, MarketPrice
from hoardstuff.lookup import SourceError
from hoardstuff.plugins import Plugin, Thing, Worth
from hoardstuff.plugins.included.brickeconomy import BrickEconomy
from hoardstuff.plugins.included.numista import Numista
from hoardstuff.plugins.included.pricecharting import PriceCharting
from hoardstuff.plugins.loading import Found, loaded

RATES = b"""<gesmes:Envelope><Cube><Cube time='2026-12-22'>
<Cube currency='USD' rate='1.2000'/><Cube currency='GBP' rate='0.9000'/></Cube></Cube></gesmes:Envelope>"""


class Prices(Plugin):
    """A service anyone may ask, that knows books."""

    key, name, kinds, about = "prices", "Book Prices", ("books",), "Prices."
    says: object = Worth(Decimal(20), "USD", "Hardcover", "https://prices.example/7")
    asked = 0

    def worth(self, thing, currency):
        type(self).asked += 1
        if isinstance(self.says, Exception):
            raise self.says
        return self.says


@pytest.fixture
def prices(monkeypatch):
    monkeypatch.setattr(Prices, "asked", 0)
    plugin = Prices()
    found = Found({**loaded().plugins, "prices": plugin})
    monkeypatch.setattr("hoardstuff.plugins.loading.loaded", lambda: found)
    return plugin


@pytest.fixture
def game(people):
    shelf = Collection.objects.create(
        owner=people["robin"], name="Games", type=CollectionType.objects.get(slug="video-games")
    )
    return Item.objects.create(
        collection=shelf, title="EarthBound", data={"platform": "Super Nintendo", "complete": "Complete"}
    )


def _key(person, service="pricecharting"):
    return Connection.objects.create(service=service, user=person, secret="secret-token")


def _market(item, amount, **more):
    return MarketPrice.objects.create(
        item=item,
        amount=amount,
        currency="USD",
        source="prices",
        asked_at=timezone.now(),
        **{"found_at": timezone.now()} | more,
    )


def _told(user, item) -> Item:
    """The thing as a page gets it for this person."""
    found = Item.objects.get(pk=item.pk)
    private.withhold(user, found)
    values.tell(user, found)
    return found


# ---- whose word counts, and who may know


def test_ones_own_value_counts_before_the_market(people, book):
    book.copies = 3
    book.save()
    assert _told(people["robin"], book).worth is None
    _market(book, 20)
    assert _told(people["robin"], book).worth == 60  # a service says what one sells for
    book.value = 100
    book.save()
    assert _told(people["robin"], book).worth == 100  # and people what all of them are worth


def test_a_value_is_as_private_as_a_price(client, people, shelf, book):
    book.value = Decimal(4321)
    book.save()
    _market(book, Decimal("76543.21"))
    shelf.public_token = "open"
    shelf.save()
    share = shelf.memberships.create(user=people["sam"], role="member")
    assert "4321" not in client.get(reverse("public_item", args=["open", book.pk])).text
    addresses = [
        reverse("item", args=[book.pk]), "/search/?from.worth=1", "/statistics/?in=all", "/report/?family=1",
        f"/export/file/?collection={shelf.pk}&format=json",
    ]  # fmt: skip
    client.force_login(people["sam"])
    for address in addresses:
        page = client.get(address)
        assert page.status_code == 200, address
        for amount in (b"4321", b"4,321", b"76543", b"76,543"):
            assert amount not in page.content, address
    assert not client.get("/search/?from.worth=1").context["page"].paginator.count
    share.role = "manager"
    share.save()
    assert "4321" in client.get(addresses[0]).text and "76543.21" in client.get(addresses[0]).text


def test_some_prices_are_only_for_whoever_has_the_key(client, people, shelf, book):
    shelf.memberships.create(user=people["sam"], role="manager")
    _market(book, Decimal("765.43"), holder=people["robin"])
    assert _told(people["robin"], book).worth and _told(people["sam"], book).worth is None
    client.force_login(people["sam"])
    exported = json.loads(client.get(f"/export/file/?collection={shelf.pk}&format=json").content)
    assert "market_price" not in exported["collections"][0]["items"][0]
    client.force_login(people["robin"])
    exported = json.loads(client.get(f"/export/file/?collection={shelf.pk}&format=json").content)
    assert exported["collections"][0]["items"][0]["market_price"]["each"] == 765.43


def test_the_form_notes_when_it_was_valued(client, people, shelf, book):
    client.force_login(people["robin"])

    def save(**more):
        address = reverse("item_edit", args=[book.pk])
        assert client.post(address, {"title": "The Hobbit", "copies": 1, **more}).status_code == 302
        book.refresh_from_db()
        return book.value, book.valued_on

    today = timezone.localdate()
    assert save(value="50") == (50, today)
    assert save(value="50", valued_on="2020-01-02") == (50, date(2020, 1, 2))
    assert save(value="50", valued_on="2020-01-02") == (50, date(2020, 1, 2))
    assert save(value="60", valued_on="2020-01-02") == (60, today)  # a new value isn't as old as the last
    assert save(valued_on="2020-01-02") == (None, None)
    assert (
        client.post(reverse("item_edit", args=[book.pk]), {"title": "x", "copies": 1, "value": "-5"}).status_code == 200
    )


def test_a_copy_set_apart_takes_its_share(people, book):
    book.copies, book.value = 3, 100
    book.save()
    apart = copies.set_apart(book, by=people["robin"])
    book.refresh_from_db()
    assert (apart.value, book.value) == (Decimal("33.33"), Decimal("66.67"))


# ---- asking services


def test_the_job_asks_when_it_is_time(people, book, prices):
    values.refresh_prices()
    price = book.market_price
    assert price.amount == 20 and price.source == "prices" and price.holder is None and prices.asked == 1
    values.refresh_prices()
    assert prices.asked == 1
    book.condition = "worn"  # it may cost something else now
    book.save()
    values.refresh_prices()
    assert prices.asked == 2
    long_ago = timezone.now() - timedelta(days=8)
    Item.objects.update(changed_at=long_ago - timedelta(days=1))
    MarketPrice.objects.update(asked_at=long_ago)
    values.refresh_prices()
    assert prices.asked == 3


def test_what_was_typed_in_gets_its_price_right_away(client, people, shelf, prices):
    client.force_login(people["robin"])
    client.post(reverse("item_new", args=[shelf.pk]), {"title": "Dune", "copies": 1, "save": "1"})
    dune = shelf.items.get(title="Dune")
    assert dune.market_price.amount == 20 and prices.asked == 1
    client.post(reverse("item_edit", args=[dune.pk]), {"title": "Dune", "copies": 1, "condition": "worn"})
    assert prices.asked == 2


def test_the_page_waits_for_the_first_price(client, monkeypatch, people, shelf, prices):
    asked = []
    monkeypatch.setattr(jobs, "soon", lambda work, *given: asked.append((work, given)))
    client.force_login(people["robin"])
    client.post(reverse("item_new", args=[shelf.pk]), {"title": "Dune", "copies": 1, "save": "1"})
    dune = shelf.items.get(title="Dune")
    page, coming = (reverse(name, args=[dune.pk]) for name in ("item", "item_price_coming"))
    assert "Looking it up." in client.get(page).text and client.get(coming).status_code == 204
    [(work, given)] = asked
    work(*given)
    assert "$20" in client.get(coming).text and "data-coming" not in client.get(page).text
    # Without an answer nobody waits for ever.
    MarketPrice.objects.all().delete()
    Item.objects.update(changed_at=timezone.now() - timedelta(minutes=2))
    assert "No price found." in client.get(coming).text and "data-coming" not in client.get(page).text


def test_each_service_has_its_own_pace(monkeypatch, book, prices):
    values.refresh_prices()
    asked_at = timezone.now() - timedelta(days=2)
    Item.objects.update(changed_at=asked_at - timedelta(days=1))
    MarketPrice.objects.update(asked_at=asked_at)
    assert not values.due(timezone.now())
    monkeypatch.setattr(Prices, "price_days", 1)
    assert values.due(timezone.now())
    monkeypatch.setenv("HOARDSTUFF_PRICE_DAYS", "3")  # which counts for all
    kept.clear()
    assert not values.due(timezone.now())


def test_a_first_failure_is_tried_again_within_the_hour(monkeypatch, book, prices):
    monkeypatch.setattr(Prices, "says", SourceError("Book Prices is down."))
    values.refresh_prices()
    assert MarketPrice.objects.get().retry_at < timezone.now() + timedelta(hours=1, minutes=1)
    assert values.due(timezone.now() + timedelta(hours=2))


def test_the_last_price_stays_until_there_is_a_newer_one(client, monkeypatch, people, book, prices):
    client.force_login(people["robin"])
    page = reverse("item", args=[book.pk])
    values.refresh_prices()
    found_at = timezone.now() - timedelta(days=30)
    Item.objects.update(changed_at=found_at - timedelta(days=1))
    MarketPrice.objects.update(asked_at=found_at, found_at=found_at)
    for says in (None, SourceError("Down.", 503), SourceError("Too many.", 429)):
        monkeypatch.setattr(Prices, "says", says)
        MarketPrice.objects.update(retry_at=None, asked_at=found_at)
        cache.clear()
        values.refresh_prices()
        price = MarketPrice.objects.get()
        assert price.amount == 20 and price.found_at == found_at, says
    cache.clear()
    day = date_format(timezone.localdate(found_at), "j F Y")
    assert f"found on {day}" in client.get(page).text
    monkeypatch.setattr(Prices, "says", None)
    said = client.post(reverse("item_price", args=[book.pk]), follow=True).text
    assert "Nobody has a newer price for it." in said and "$20" in said
    # A note changes nothing about it, but another condition does.
    book.refresh_from_db()
    book.notes = "From Ann"
    book.save()
    values.refresh_prices()
    assert MarketPrice.objects.get().amount == 20
    book.condition = "worn"
    book.save()
    monkeypatch.setattr(Prices, "says", SourceError("Down."))
    values.refresh_prices()
    assert MarketPrice.objects.get().amount is None


def test_the_oldest_price_is_asked_about_first(monkeypatch, shelf, book, prices):
    made = [book, *(Item.objects.create(collection=shelf, title=title) for title in ("Dune", "Kim", "Emma"))]
    now = timezone.now()
    Item.objects.update(changed_at=now - timedelta(days=90))
    for item, days in zip(made, (20, 40, 30), strict=False):
        _market(item, 5)
        MarketPrice.objects.filter(item=item).update(asked_at=now - timedelta(days=days))
    assert [item.title for item in values.due(now)] == ["Emma", "Dune", "Kim", "The Hobbit"]
    # A service that had enough is asked about the same ones again after its rest.
    monkeypatch.setattr(Prices, "says", SourceError("Too many.", 429))
    values.refresh_prices()
    assert not values.due(timezone.now())
    cache.clear()
    later = timezone.now() + timedelta(seconds=values.REST + 60)
    assert [item.title for item in values.due(later)] == ["Emma", "Dune", "Kim", "The Hobbit"]


@pytest.mark.parametrize(
    ("kind", "more", "address"),
    [
        ("lego", {"data": {"set_number": "75192"}}, "https://www.brickeconomy.com/set/75192-1/"),
        ("coins", {"data": {"numista": "N# 420"}}, "https://en.numista.com/catalogue/pieces420.html"),
        ("video-games", {"data": {"platform": "Super Nintendo"}},
         "https://www.pricecharting.com/search-products?type=prices&q=It+Super+Nintendo"),
        ("card-games", {"source": "tcgdex", "series": "Base Set"},
         "https://www.tcgplayer.com/search/pokemon/product?q=It+Base+Set"),
        ("card-games", {}, ""), ("video-games", {"data": {"format": "Digital"}}, ""),
    ],
)  # fmt: skip
def test_people_can_look_for_themselves_without_a_key(client, people, kind, more, address):
    shelf = Collection.objects.create(owner=people["robin"], name="Mine", type=CollectionType.objects.get(slug=kind))
    item = Item.objects.create(collection=shelf, title="It", **more)
    assert values.page_of(item).get("url", "") == address
    client.force_login(people["robin"])
    page = client.get(reverse("item", args=[item.pk])).text
    assert ("Today's price at" in page) == bool(address)


def test_the_setting_stops_the_job(monkeypatch, book, prices):
    monkeypatch.setenv("HOARDSTUFF_PRICE_DAYS", "0")
    values.refresh_prices()
    assert not prices.asked


def test_a_failure_keeps_the_last_price_and_waits(monkeypatch, people, book, prices):
    values.refresh_prices()
    MarketPrice.objects.update(asked_at=timezone.now() - timedelta(days=30))
    monkeypatch.setattr(Prices, "says", SourceError("Book Prices is down."))
    values.refresh_prices()
    values.refresh_prices()
    book.refresh_from_db()
    assert prices.asked == 2 and book.market_price.amount == 20 and book.market_price.retry_at


def test_a_service_that_had_enough_is_left_alone(monkeypatch, shelf, book, prices):
    Item.objects.create(collection=shelf, title="Another")
    monkeypatch.setattr(Prices, "says", SourceError("Too many.", 429))
    values.refresh_prices()
    assert prices.asked == 1 and MarketPrice.objects.filter(amount=None).count() == 2


def test_a_mistake_in_a_plugin_stops_nothing(monkeypatch, shelf, book, prices):
    monkeypatch.setattr(Prices, "says", KeyError("changed"))
    values.refresh_prices()
    assert MarketPrice.objects.get().amount is None


def test_prices_are_converted(monkeypatch, book, prices, web):
    web.answers["ecb.europa.eu"] = RATES
    monkeypatch.setenv("HOARDSTUFF_CURRENCY", "£")
    price = values.ask(book)
    assert (price.amount, price.currency) == (15, "GBP") and price.about == "Hardcover, converted from USD"
    monkeypatch.setenv("HOARDSTUFF_CURRENCY", "€")
    assert values.due(timezone.now()).count() == 1  # that price is no use any more


@pytest.mark.parametrize(
    ("symbol", "code", "ours"),
    [("$", "", "USD"), ("€", "", "EUR"), ("CHF", "", "CHF"), ("kr", "", ""), ("kr", "sek", "SEK"), ("$", "CAD", "CAD")],
)
def test_what_the_currency_is(db, monkeypatch, symbol, code, ours):
    monkeypatch.setenv("HOARDSTUFF_CURRENCY", symbol)
    monkeypatch.setenv("HOARDSTUFF_CURRENCY_CODE", code)
    assert rates.ours() == ours


def test_a_personal_key_works_only_for_ones_own_things(client, people, game, web):
    web.answers["pricecharting.com"] = {
        "status": "success", "id": "6910", "product-name": "EarthBound", "console-name": "Super Nintendo",
        "cib-price": 42995, "loose-price": 17244, "new-price": 53000,
    }  # fmt: skip
    game.collection.memberships.create(user=people["sam"], role="manager")
    _key(people["sam"])
    values.refresh_prices()
    assert not web.asked  # it's Robin's game, and Robin has no key
    _key(people["robin"])
    values.refresh_prices()
    price = MarketPrice.objects.get()
    assert price.amount == Decimal("429.95") and price.holder == people["robin"]
    client.force_login(people["sam"])
    assert "Check the market price" not in client.get(reverse("item", args=[game.pk])).text
    assert client.post(reverse("item_price", args=[game.pk])).status_code == 404
    client.force_login(people["robin"])
    page = client.get(reverse("item", args=[game.pk])).text
    assert "$429.95" in page and "Only you see this price" in page and "Check the market price" in page
    # Once the key is gone, so is what it gave.
    client.post("/sources/", {"own-pricecharting_clear": "on"})
    assert not MarketPrice.objects.exists()


def test_the_server_cannot_hold_a_personal_key(client, people, monkeypatch):
    client.force_login(people["alex"])
    assert client.get("/sources/").text.count('name="own-numista"') == 1
    monkeypatch.setenv("HOARDSTUFF_PLUGIN_NUMISTA_KEY", "the-servers")
    assert not Numista.ready()


def test_the_button_asks_now(client, people, book, prices):
    client.force_login(people["robin"])
    page = client.post(reverse("item_price", args=[book.pk]), follow=True)
    assert "Book Prices has a price for it." in page.text and "$20" in page.text


# ---- the services


@pytest.fixture
def with_key(monkeypatch):
    for plugin in (PriceCharting, BrickEconomy, Numista):
        monkeypatch.setattr(plugin, "lookup_login", classmethod(lambda cls: ("", "secret")))


def test_pricecharting(db, web, with_key):
    answer = {
        "status": "success", "id": "6910", "product-name": "EarthBound", "console-name": "Super Nintendo",
        "cib-price": 42995, "loose-price": 17244,
    }  # fmt: skip
    web.answers["pricecharting.com"] = answer
    ask = PriceCharting().worth
    thing = Thing("EarthBound", "videogames", data={"platform": "Super Nintendo", "complete": "Complete"})
    found = ask(thing, "EUR")
    assert (found.amount, found.currency, found.url[-10:]) == (Decimal("429.95"), "USD", "/game/6910")
    assert ask(Thing("EarthBound", data={"platform": "Super Nintendo"}), "USD").amount == Decimal("172.44")
    # Its search always finds something.
    assert ask(Thing("Earth Defense", data={"platform": "Super Nintendo"}), "USD") is None
    assert ask(Thing("EarthBound", data={"platform": "Nintendo DS"}), "USD") is None
    assert ask(Thing("EarthBound", data={"platform": "Super Nintendo", "complete": "Sealed"}), "USD") is None
    assert ask(Thing("EarthBound", identifier="0045496830434", data={"format": "Digital"}), "USD") is None
    # A barcode is sure enough by itself.
    assert ask(Thing("Mother 2", identifier="0045496830434"), "USD").amount == Decimal("172.44")
    assert "upc=045496830434" in web.asked[-1][0]


def test_brickeconomy(db, web, with_key):
    web.answers["set/75192-1"] = {
        "data": {"set_number": "75192-1", "current_value_new": 604.61, "current_value_used": 519.99, "currency": "EUR"}
    }
    ask = BrickEconomy().worth
    sealed = ask(Thing("Falcon", data={"set_number": "75192-1", "state": "Sealed"}), "EUR")
    assert (sealed.amount, sealed.currency) == (Decimal("604.61"), "EUR")
    assert ask(Thing("Falcon", data={"set_number": "75192", "state": "Complete"}), "EUR").amount == Decimal("519.99")
    assert web.asked[-1][1]["x-apikey"] == "secret"
    assert ask(Thing("Falcon"), "EUR") is None and ask(Thing("x", data={"set_number": "../me"}), "EUR") is None


def test_numista(db, web, with_key):
    web.answers["issues/11/prices"] = {
        "currency": "EUR",
        "prices": [{"grade": "f", "price": 3}, {"grade": "vf", "price": 180}],
    }
    web.answers["types/420/issues"] = [
        {"id": 10, "gregorian_year": 1921, "mint_letter": "D"}, {"id": 11, "gregorian_year": 1921, "mint_letter": "S"},
        {"id": 12, "gregorian_year": 1922},
    ]  # fmt: skip
    ask = Numista().worth
    coin = {"numista": "N#420", "grade": "Very fine", "mint_mark": "s"}
    found = ask(Thing("Dollar", year=1921, data=coin), "EUR")
    assert (found.amount, found.currency) == (180, "EUR")
    assert ask(Thing("Dollar", year=1921, data={**coin, "mint_mark": ""}), "EUR") is None  # either of two
    assert ask(Thing("Dollar", year=1921, data={**coin, "grade": ""}), "EUR") is None
    assert ask(Thing("Dollar", year=1950, data=coin), "EUR") is None


# ---- statistics and the report


def test_statistics_say_what_it_is_worth(client, people, shelf, book):
    book.value = 80
    book.save()
    _market(Item.objects.create(collection=shelf, title="Dune", copies=2), 100)
    Item.objects.create(collection=shelf, title="Kim")
    client.force_login(people["robin"])
    page = client.get("/statistics/")
    assert page.context["worth"] == "$280" and (page.context["valued"], page.context["valued_of"]) == (2, 3)
    assert [one["item"].title for one in page.context["dearest"]] == ["Dune", "The Hobbit"]
    assert page.context["oldest"] == timezone.localdate() and "The oldest is from" in page.text
    found = client.get(page.context["dearest_all"]).context["page"]
    assert [item.title for item in found] == ["Dune", "The Hobbit"]


@pytest.fixture
def home(people, family):
    """Things of Alex and Sam in a family's collection, and one of Robin's that Alex manages."""
    from hoardstuff.inventory import places

    books = CollectionType.objects.get(slug="books")
    shelf = Collection.objects.create(owner=people["alex"], name="Ours", type=books, joint=True)
    shelf.memberships.create(group=family, role="member")
    study, attic = (places.from_text(f"Home > {room} > Shelf", family) for room in ("Study", "Attic"))
    made = {}
    for title, owner, place, price, value in (
        ("Old atlas", "alex", study, 10, 900), ("Paperback", None, study, 5, None),
        ("Loose page", None, None, None, None),
        ("Sam's diary", "sam", attic, 40, None),
    ):  # fmt: skip
        made[title] = Item.objects.create(
            collection=shelf, title=title, owner=people.get(owner), place=place, price=price, value=value
        )
    club = Collection.objects.create(owner=people["robin"], name="Club", type=books)
    club.memberships.create(user=people["alex"], role="manager")
    Item.objects.create(collection=club, title="Robin's treasure", value=5000)
    return made


def _rooms(page) -> dict:
    return {room.name: [line.item.title for line in room.lines] for room in page.context["rooms"]}


def test_the_report_goes_room_by_room(client, people, home):
    client.force_login(people["alex"])
    page = client.get("/report/")
    assert _rooms(page) == {"Home › Study": ["Old atlas", "Paperback"], "": ["Loose page"]}
    assert (page.context["sum"], page.context["worth"], page.context["paid"]) == (905, 900, 5)
    assert page.context["unknown"] == 1 and "Robin&#x27;s treasure" not in page.text
    assert client.get("/report/?by=collection").context["rooms"][0].name == "Ours"


def test_the_report_can_have_the_familys_things(client, people, home):
    client.force_login(people["alex"])
    page = client.get("/report/?family=1")
    assert _rooms(page)["Home › Attic"] == ["Sam's diary"] and page.context["sum"] == 945
    # Someone who may not know what it cost doesn't get to see it here either.
    client.force_login(people["sam"])
    assert "Old atlas" not in client.get("/report/?family=1").text


def test_what_is_worth_little_is_only_added_up(client, people, home):
    client.force_login(people["alex"])
    page = client.get("/report/?least=50")
    assert _rooms(page) == {"Home › Study": ["Old atlas"], "": ["Loose page"]} and page.context["sum"] == 905
    assert "And 1 thing under $50, $5.00." in page.text


@pytest.mark.parametrize("query", ["least=x", "least=-3", "least=NaN", "in=999", "in=x", "by=x"])
def test_odd_addresses_dont_break_the_report(client, people, home, query):
    client.force_login(people["alex"])
    assert client.get(f"/report/?{query}").context["total"] == 3


def test_the_report_takes_as_many_queries_for_more_things(client, asks, people, home):

    client.force_login(people["alex"])

    queries = partial(asks, client, "/report/")

    queries()
    before = queries()
    for n in range(30):
        Item.objects.create(collection=home["Paperback"].collection, title=f"Book {n}", value=n)
    assert queries() == before


def test_the_report_leaves_out_bare_numbers(client, people, home):
    Item.objects.filter(pk=home["Old atlas"].pk).update(data={"format": "Hardcover", "pages": 41735})
    client.force_login(people["alex"])
    text = client.get("/report/?by=collection").text
    assert "Hardcover" in text and "41735" not in text


# ---- what was removed


@pytest.fixture
def removed(shelf):
    """One thing for each way to go, all worth something, and one in a collection that is in the bin."""
    gone = {how: Item.objects.create(collection=shelf, title=f"Gone {how}", value=500) for how in Item.Gone.values}
    for how, item in gone.items():
        removing.let_go(item, how)
    gone["bin"] = Item.objects.create(collection=shelf, title="Gone bin", value=500)
    removing.put_in_bin(gone["bin"], by=shelf.owner)
    other = Collection.objects.create(owner=shelf.owner, name="Old shelf", type=shelf.type)
    gone["shelf"] = Item.objects.create(collection=other, title="Gone shelf", value=500)
    removing.put_in_bin(other, by=shelf.owner)
    return gone


def test_removed_things_are_worth_nothing_in_statistics(client, people, book, removed):
    book.value = 80
    book.save()
    client.force_login(people["robin"])
    page = client.get("/statistics/")
    assert page.context["worth"] == "$80" and (page.context["valued"], page.context["valued_of"]) == (1, 1)
    assert [one["item"].title for one in page.context["dearest"]] == ["The Hobbit"]
    found = client.get(page.context["dearest_all"]).context["page"]
    assert [item.title for item in found] == ["The Hobbit"]


def test_removed_things_are_not_insured(client, people, book, removed):
    client.force_login(people["robin"])
    for query in ("", "?by=collection", "?family=1", f"?in={removed['shelf'].collection_id}"):
        page = client.get(f"/report/{query}")
        assert page.context["total"] == 1 and page.context["worth_of"] == 0
        assert "The Hobbit" in page.text and "Gone" not in page.text and "Old shelf" not in page.text


def test_nobody_is_asked_about_removed_things(book, prices, removed):
    assert list(values.due(timezone.now())) == [book]
    values.refresh_prices()
    assert prices.asked == 1 and MarketPrice.objects.get().item == book
    # A thing that is put back is asked about again.
    removing.put_back(removed["bin"])
    values.refresh_prices()
    assert prices.asked == 2 and MarketPrice.objects.filter(item=removed["bin"]).exists()


def test_several_copies_that_go_take_their_share_of_the_worth(people, book):
    book.copies, book.value = 4, 100
    book.save()
    apart = copies.set_apart(book, by=people["robin"], count=3)
    book.refresh_from_db()
    assert (apart.copies, apart.value) == (3, 75) and (book.copies, book.value) == (1, 25)
