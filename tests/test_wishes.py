"""Wish lists: who sees them, that their owner never learns of a gift, and what shops' pages say."""

import json
import re
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import resolve, reverse
from django.utils import timezone

from hoardstuff import jobs, siteconfig
from hoardstuff.https.middleware import loggable
from hoardstuff.inventory import covers
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lookup import Candidate
from hoardstuff.urls import urlpatterns
from hoardstuff.wishes import arriving, pages, prices, stores
from hoardstuff.wishes.models import Gift, Wish, WishLink, WishList

from .conftest import Answer


@pytest.fixture
def books(db):
    return CollectionType.objects.get(slug="books")


@pytest.fixture
def xmas(people):
    return WishList.objects.create(owner=people["robin"], name="Christmas", note="Shoe size 42")


@pytest.fixture
def dune(xmas, books):
    return Wish.objects.create(list=xmas, type=books, title="Dune", maker="Frank Herbert", identifier="9780441013593")


@pytest.fixture
def shared(xmas):
    xmas.public_token = "token"
    xmas.save()
    return reverse("public_wishes", args=["token"])


PRODUCT = {
    "@context": "https://schema.org", "@type": "Product", "name": "Copper  kettle", "brand": {"name": "Hob & Co"},
    "image": ["http://shop.example/kettle.jpg"], "gtin13": "9780441013593",
    "offers": {"@type": "Offer", "price": "49.5", "priceCurrency": "EUR"},
}  # fmt: skip


def _shop(data, head=""):
    block = f'<script type="application/ld+json">{json.dumps(data)}</script>' if data else ""
    return f"<html><head><title>A shop</title>{head}{block}</head><body></body></html>".encode()


# ---- who sees them


def _addresses(xmas, dune):
    """Every address about one list: whether it changes something, whether only its owner may."""
    one, thing = [xmas.pk], [xmas.pk, dune.pk]
    return [
        (reverse("wish_list", args=one), "get", False),
        (reverse("wish_cover", args=[*thing, "x.jpg"]), "missing", False),
        (reverse("wish_gift", args=thing), "gift", False),
        *((reverse(name, args=one), "get", True) for name in ("wish_list_settings", "wish_add", "wish_new")),
        (reverse("wish_edit", args=thing), "get", True),
        *((reverse(name, args=one), "post", True) for name in ("wish_list_sharing", "wish_list_public")),
        *((reverse(name, args=thing), "post", True) for name in ("wish_links", "wish_got", "wish_delete")),
        (reverse("wish_list_delete", args=one), "post", True),
    ]


def test_wishes_stand_as_things_of_their_type_do(client, people, xmas, dune):
    Wish.objects.create(list=xmas, type=CollectionType.objects.get(slug="lego"), title="X-Wing", maker="Star Wars")
    Wish.objects.create(list=xmas, title="Kettle")
    client.force_login(people["robin"])
    page = client.get(reverse("wishes")).text
    assert page.count('class="front box"') == 1 and page.count('class="spine') == 2
    assert 'aria-label="X-Wing, Star Wars"' in page and 'aria-label="Dune, Frank Herbert"' in page


@pytest.mark.parametrize("given", [False, True])
def test_others_only_look_and_only_when_shared(client, people, xmas, dune, given):
    if given:
        xmas.memberships.create(user=people["sam"])
    client.force_login(people["sam"])
    for url, method, own in _addresses(xmas, dune):
        status = (client.post if method in ("post", "gift") else client.get)(url).status_code
        allowed = {"get": 200, "missing": 404, "gift": 302}.get(method)
        assert status == (404 if not given else 403 if own else allowed), url
    assert (xmas.href in client.get(reverse("wishes")).text) == given
    assert Wish.objects.exists()
    client.force_login(people["alex"])  # runs the server
    assert client.get(xmas.href).status_code == 404


def test_no_address_is_left_out_of_that(xmas, dune):
    checked = {resolve(url).url_name for url, *_ in _addresses(xmas, dune)}
    assert checked == {path.name for path in urlpatterns if str(path.pattern).startswith("wishes/<")}


def test_a_group_sees_it_while_one_is_in_the_group(client, people, xmas, dune, family):
    family.people.create(user=people["robin"])
    client.force_login(people["robin"])
    client.post(reverse("wish_list_sharing", args=[xmas.pk]), {"who": f"g{family.pk}"})
    client.force_login(people["sam"])
    assert "Dune" in client.get(xmas.href).text
    family.people.filter(user=people["sam"]).delete()
    assert client.get(xmas.href).status_code == 404


def test_the_public_page_and_when_it_stops(client, people, xmas, dune, shared):
    page = client.get(shared)
    assert "Dune" in page.text and "Shoe size 42" in page.text and "noindex" in page["X-Robots-Tag"]
    assert f"/wishes/{xmas.pk}/" not in page.text
    assert "token" not in loggable(shared)
    siteconfig.save("public_links", "")
    assert client.get(shared).status_code == 404
    siteconfig.save("public_links", "true")
    client.force_login(people["robin"])
    client.post(reverse("wish_list_public", args=[xmas.pk]), {"stop": "1"})
    assert client.get(shared).status_code == 404
    client.post(reverse("wish_list_public", args=[xmas.pk]))
    xmas.refresh_from_db()
    assert xmas.public_token not in ("", "token")
    assert client.get("/shared/wishes//").status_code == 404
    people["robin"].is_active = False
    people["robin"].save()
    assert client.get(reverse("public_wishes", args=[xmas.public_token])).status_code == 404


def test_wishes_are_not_things_someone_has(client, people, dune):
    client.force_login(people["robin"])
    assert "Frank Herbert" not in client.get("/").text + client.get(reverse("search"), {"q": "herbert"}).text
    assert not Item.objects.exists()


# ---- gifts


def test_a_stranger_marks_a_gift_and_takes_it_back(client, xmas, dune, shared):
    url = reverse("public_gift", args=["token", dune.pk])
    aunt, uncle = client, Client()
    aunt.post(url, {"name": "Aunt May"})
    assert "by you" in aunt.get(shared).text
    page = uncle.get(shared).text
    assert "Taken" in page and "by Aunt May" in page and "I&#x27;ll give this" not in page
    uncle.post(url, {"name": "Ben"})  # too late
    uncle.post(url, {"undo": "1"})  # and not his
    assert Gift.objects.get().name == "Aunt May"
    aunt.post(url, {"undo": "1"})
    assert not Gift.objects.exists() and "Aunt May" not in uncle.get(shared).text


def test_several_people_can_give_some_of_several(client, people, xmas, dune):
    Wish.objects.update(count=2)
    url = reverse("wish_gift", args=[xmas.pk, dune.pk])
    for name in ("sam", "alex"):
        xmas.memberships.create(user=people[name])
        client.force_login(people[name])
        client.post(url)
    page = client.get(xmas.href).text
    assert "Taken" in page and "1 by you" in page and "by Sam" in page
    client.post(url)
    assert Gift.objects.count() == 2


def test_the_owner_never_learns_of_a_gift(client, people, xmas, dune, shared):
    client.force_login(people["robin"])
    seen = [xmas.href, reverse("wishes"), shared, reverse("wish_edit", args=[xmas.pk, dune.pk])]
    seen.append(reverse("wish_list_settings", args=[xmas.pk]))

    def look():
        return [_plain(client.get(url).text) for url in seen]

    before = look()
    Client().post(reverse("public_gift", args=["token", dune.pk]), {"name": "Aunt May"})
    assert Gift.objects.exists()
    assert look() == before
    for url in (reverse("public_gift", args=["token", dune.pk]), reverse("wish_gift", args=[xmas.pk, dune.pk])):
        assert client.post(url).status_code == 403
        assert client.post(url, {"undo": "1"}).status_code == 403


def _plain(page: str) -> str:
    return re.sub(r'name="csrfmiddlewaretoken" value="\w+"', "", page)


def test_a_list_without_gifts(client, xmas, dune, shared):
    WishList.objects.update(gifts=False)
    assert "give" not in client.get(shared).text
    assert client.post(reverse("public_gift", args=["token", dune.pk])).status_code == 403


# ---- filling them


def test_lists_have_names_and_one_is_not_made_twice(client, people):
    client.force_login(people["robin"])
    for name in ("Christmas", "  christmas ", "For me", " "):
        client.post(reverse("wishes"), {"name": name})
    assert [one.name for one in WishList.objects.all()] == ["Christmas", "For me"]


def test_anything_by_hand(client, people, xmas, picture, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    client.force_login(people["robin"])
    file = SimpleUploadedFile("sock.png", picture())
    sent = {"title": "Socks", "count": "3", "note": "Warm ones", "cover_file": file, "url": "shop.example/socks"}
    client.post(reverse("wish_new", args=[xmas.pk]), sent)
    socks = Wish.objects.get()
    assert (socks.type, socks.count, socks.links.get().url) == (None, 3, "https://shop.example/socks")
    socks.list = xmas
    assert client.get(socks.small_cover_href).status_code == 200
    assert "3 of them" in client.get(xmas.href).text
    client.post(reverse("wish_edit", args=[xmas.pk, socks.pk]), {"title": "Wool socks", "count": "1"})
    socks.refresh_from_db()
    assert (socks.title, socks.count) == ("Wool socks", 1) and socks.cover


def test_a_picture_goes_with_its_wish(people, xmas, picture, settings, tmp_path, django_capture_on_commit_callbacks):
    settings.MEDIA_ROOT = tmp_path
    wish = Wish(list=xmas, title="Socks")
    wish.show(covers.read(picture()))
    wish.save()
    assert len(list(tmp_path.rglob("*.jpg"))) == 3
    with django_capture_on_commit_callbacks(execute=True):
        people["robin"].delete()
    assert not list(tmp_path.rglob("*.jpg")) and not Wish.objects.exists()


FOUND = Candidate(
    title="Dune", source="openlibrary", source_id="OL1M", maker="Frank Herbert", year=1965, identifier="9780441013593",
    data={"format": "Paperback", "pages": 412, "publisher": "Ace"},
)  # fmt: skip


def test_from_a_lookup_to_the_list_to_the_shelf(client, people, xmas, shelf, web):
    client.force_login(people["robin"])
    client.post(reverse("wish_add", args=[xmas.pk]), {"type": "books", "candidate": FOUND.signed})
    wish = Wish.objects.get()
    page = client.get(xmas.href).text
    assert "Ace" in page and "Robin&#x27;s books" in page
    url = reverse("wish_got", args=[xmas.pk, wish.pk])
    for _ in range(2):  # pressed twice
        client.post(url, {"to": shelf.pk})
    item = Item.objects.get()
    assert (item.collection, item.title, item.data["pages"], item.source) == (shelf, "Dune", 412, "openlibrary")
    assert item.acquired_on == timezone.localdate() and not item.edited
    assert client.get(xmas.href).context["total"] == 0
    client.post(url, {"undo": "1"})
    assert client.get(xmas.href).context["total"] == 1


def test_it_only_goes_where_one_may_add(client, people, xmas, dune, shelf, books):
    other = Collection.objects.create(owner=people["alex"], name="Alex's", type=books)
    client.force_login(people["robin"])
    url = reverse("wish_got", args=[xmas.pk, dune.pk])
    assert client.post(url, {"to": other.pk}).status_code == 404
    share = other.memberships.create(user=people["robin"], role="viewer")
    assert client.post(url, {"to": other.pk}).status_code == 403
    records = Collection.objects.create(
        owner=people["robin"], name="Records", type=CollectionType.objects.get(slug="music")
    )
    assert client.post(url, {"to": records.pk}).status_code == 404
    share.role = "member"
    share.save()
    client.post(url, {"to": other.pk})
    assert Item.objects.get().owner == people["robin"]


def test_searching_says_what_one_has(client, people, xmas, book, monkeypatch):
    from hoardstuff import lookup

    Item.objects.update(identifier=FOUND.identifier)
    result = lookup.Result("dune", candidates=[FOUND])
    monkeypatch.setattr(lookup, "find", lambda *args, **kwargs: result)
    client.force_login(people["robin"])
    page = client.get(reverse("wish_add", args=[xmas.pk]), {"type": "books", "q": "dune"}).text
    assert "Wish for this" in page and "You have this in Robin&#x27;s books" in page.replace("\n", "")


def test_wanted_lists_of_a_file_become_wishes(client, people, shelf):
    client.force_login(people["robin"])
    file = b"Title,Author,Shelf\nDune,Frank Herbert,Wish list\nEmma,Jane Austen,Mine\nDune,Frank Herbert,Wish list\n"
    client.post(reverse("import", args=[shelf.pk]), {"files": SimpleUploadedFile("mine.csv", file)})
    from hoardstuff.importing.models import Upload

    page = reverse("import_check", args=[shelf.pk, Upload.objects.get().pk])
    keys = {row["name"]: row["key"] for row in client.get(page).context["lists"]}
    sent = {"save": "1", "list": keys["Mine"], "wish": keys["Wish list"], "wish_list": "Books"}
    client.post(page, sent)
    assert [item.title for item in Item.objects.all()] == ["Emma"]
    assert [(wish.title, wish.list.name) for wish in Wish.objects.all()] == [("Dune", "Books")]


# ---- shops


def test_a_link_fills_in_the_wish(client, people, xmas, web, picture, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    web.answers |= {"shop.example/kettle.jpg": picture(), "shop.example/p": _shop(PRODUCT)}
    client.force_login(people["robin"])
    client.post(reverse("wish_add", args=[xmas.pk]), {"url": "https://shop.example/p"})
    kettle = Wish.objects.get()
    assert (kettle.title, kettle.maker, bool(kettle.cover)) == ("Copper kettle", "Hob & Co", True)
    assert "€49.50" in client.get(xmas.href).text


def test_a_shop_that_says_nothing_leaves_the_form(client, people, xmas, web):
    client.force_login(people["robin"])
    answer = client.post(reverse("wish_add", args=[xmas.pk]), {"url": "https://closed.example/p"}, follow=True)
    assert 'value="https://closed.example/p"' in answer.text and not Wish.objects.exists()


@pytest.mark.parametrize("url", ["javascript:alert(1)", "ftp://shop.example/x", "nonsense", "data:text/html,x"])
def test_only_web_pages_can_be_linked(client, people, xmas, dune, url):
    client.force_login(people["robin"])
    client.post(reverse("wish_links", args=[xmas.pk, dune.pk]), {"url": url})
    client.post(reverse("wish_new", args=[xmas.pk]), {"title": "X", "count": "1", "url": url})
    assert not WishLink.objects.exists()


@pytest.mark.parametrize(
    ("body", "price"),
    [
        (_shop(PRODUCT), ("49.50", "EUR")),
        (_shop({"@graph": [{"@type": "WebPage"}, PRODUCT]}), ("49.50", "EUR")),
        (_shop([{**PRODUCT, "offers": {"lowPrice": 1299, "priceCurrency": "usd"}}]), ("1299.00", "USD")),
        (
            _shop({**PRODUCT, "offers": [{"priceSpecification": {"price": "1.299,50", "priceCurrency": "EUR"}}]}),
            ("1299.50", "EUR"),
        ),
        (
            _shop(None, '<meta property="og:price:amount" content="1,299.00"><meta property="og:price:currency" '
                  'content="GBP">'),
            ("1299.00", "GBP"),
        ),
        (_shop({**PRODUCT, "offers": {"price": "0", "priceCurrency": "EUR"}}), None),
        (_shop({**PRODUCT, "offers": {"price": "NaN", "priceCurrency": "EUR"}}), None),
        (_shop({**PRODUCT, "offers": {"price": "5"}}), None),
        (_shop({"@type": "Product", "name": {"name": ["x"]}, "offers": "no", "image": []}), None),
        (b'<script type="application/ld+json">' + b"[" * 100_000, None),
        (b"\xff\xfe<![broken <title>", None),
    ],
)  # fmt: skip
def test_prices_on_pages(web, body, price):
    web.answers["shop.example"] = body
    try:
        page = pages.ask("https://shop.example/p")
    except pages.Unreadable:
        assert price is None
        return
    assert (page.price, page.currency) == ((Decimal(price[0]), price[1]) if price else (None, ""))


def test_prices_are_asked_again_and_old_ones_go(web, dune):
    now = timezone.now()
    long_ago = now - timedelta(days=4)
    common = {"wish": dune, "price": 10, "priced_at": long_ago, "asked_at": long_ago}
    live = WishLink.objects.create(url="https://shop.example/live", currency="EUR", **common)
    typed = WishLink.objects.create(url="https://shop.example/typed", **common)
    fresh = WishLink.objects.create(url="https://shop.example/fresh", currency="EUR", **common | {"asked_at": now})
    old = {"priced_at": now - timedelta(days=31)}
    gone = WishLink.objects.create(url="https://gone.example/", currency="EUR", **common | old)
    web.answers["shop.example"] = _shop(PRODUCT)
    prices.refresh_prices()
    for link in (live, typed, fresh, gone):
        link.refresh_from_db()
    assert [link.price for link in (live, typed, fresh, gone)] == [Decimal("49.50"), 10, 10, None]
    assert len(web.asked) == 2


def test_a_typed_price_stays(client, people, xmas, dune, web):
    web.answers["shop.example"] = _shop(PRODUCT)
    client.force_login(people["robin"])
    client.post(reverse("wish_links", args=[xmas.pk, dune.pk]), {"url": "https://shop.example/p", "price": "45"})
    assert "$45.00" in client.get(xmas.href).text


def test_searches_at_shops(dune, people, xmas, books):
    def urls(wish, site="www.amazon.com"):
        return {shop.name: shop.url for shop in stores.of_wish(wish, site)[1]}

    assert "Amazon" not in urls(dune)  # its page is known
    dune.identifier = "9798640841732"
    assert urls(dune)["Amazon"] == "https://www.amazon.com/s?k=9798640841732"
    assert urls(dune, "amazon.co.uk")["Bookshop.org"].startswith("https://uk.bookshop.org/")
    assert urls(dune, "amazon.co.uk")["eBay"].startswith("https://www.ebay.co.uk/")
    assert "Bookshop.org" not in urls(dune, "amazon.de")
    assert "Amazon" not in urls(dune, "none") and "Amazon" not in urls(dune, "amazon.com.evil.example")
    game = Wish.objects.create(list=xmas, title="Portal & 2", type=CollectionType.objects.get(slug="video-games"))
    game.found = {"data": {"platform": "Windows"}}
    assert urls(game)["Steam"].endswith("term=Portal+%26+2+Windows")
    assert set(urls(Wish.objects.create(list=xmas, title="Socks"))) == {"Amazon", "eBay"}


def test_a_long_list_takes_no_more_queries(client, people, xmas, dune, shared, django_assert_max_num_queries):
    Wish.objects.bulk_create(Wish(list=xmas, title=f"Wish {n}", type=dune.type) for n in range(50))
    with django_assert_max_num_queries(12):
        client.get(shared)
    client.force_login(people["robin"])
    with django_assert_max_num_queries(25):
        client.get(xmas.href)
    with django_assert_max_num_queries(25):
        client.get(reverse("wishes"))


def test_a_link_from_elsewhere_asks_which_list(client, people, xmas):
    client.force_login(people["robin"])
    asked = "?title=Dune+Messiah&maker=Frank+Herbert&year=1969&type=books"
    page = client.get(reverse("wish_start") + asked, follow=True).text  # there is only one list
    assert 'value="Dune Messiah"' in page and 'value="1969"' in page and "selected>Books" in page
    WishList.objects.create(owner=people["robin"], name="Birthday")
    page = client.get(reverse("wish_start") + asked).text
    assert "Christmas" in page and "Birthday" in page and "title=Dune+Messiah&amp;maker" in page
    answer = client.post(reverse("wish_start") + asked, {"name": "Books"})
    assert "title=Dune+Messiah" in answer["Location"] and WishList.objects.filter(name="Books").exists()


@pytest.mark.parametrize("host", ["www.amazon.com", "amazon.co.uk", "a.co"])
def test_amazon_pages_are_never_asked_for(monkeypatch, host):
    monkeypatch.setattr(covers, "download", lambda url: pytest.fail("asked"))
    with pytest.raises(pages.Unreadable):
        pages.ask(f"https://{host}/dp/0441013597")


# ---- what follows after adding


@pytest.fixture
def later(monkeypatch):
    """What would be done after the page has answered."""
    asked = []
    monkeypatch.setattr(jobs, "soon", lambda work, *given: asked.append((work, given)))
    return lambda: [work(*given) for work, given in asked]


@pytest.fixture
def wished(client, people, xmas, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    client.force_login(people["robin"])
    found = replace(FOUND, cover_url="https://covers.example/dune.jpg")

    def one():
        client.post(reverse("wish_add", args=[xmas.pk]), {"type": "books", "candidate": found.signed})
        return Wish.objects.get()

    return one


BOOK = {"openlibrary.org/books/OL1M": {"edition_name": "First"}}


def test_a_wish_does_not_wait_for_its_picture(client, wished, xmas, later, web, picture):
    web.answers |= {"covers.example": picture(), **BOOK}
    dune = wished()
    assert (dune.title, dune.cover, web.asked) == ("Dune", "", [])
    client.post(
        reverse("wish_edit", args=[xmas.pk, dune.pk]), {"title": "Dune, for Sam", "type": dune.type_id, "count": 1}
    )
    later()
    dune.refresh_from_db()
    assert dune.title == "Dune, for Sam" and dune.cover and dune.ask_at is None
    assert dune.found["data"]["edition"] == "First"


def test_a_picture_that_fails_is_fetched_later(wished, web, picture):
    web.answers |= {"covers.example": Answer(b"", 503), **BOOK}
    dune = wished()
    assert dune.ask_tries == 1 and dune.ask_at > timezone.now() and dune.found["data"]["edition"] == "First"
    web.answers["covers.example"] = picture()
    arriving.fetch_wishes()  # too early
    assert not Wish.objects.get().cover
    Wish.objects.update(ask_at=timezone.now())
    arriving.fetch_wishes()
    dune.refresh_from_db()
    assert dune.cover and (dune.ask_at, dune.ask_tries) == (None, 0)


def test_it_stops_trying_in_the_end(wished, web):
    web.answers |= {"covers.example": Answer(b"", 503), **BOOK}
    dune = wished()
    for _ in range(5):
        Wish.objects.exclude(ask_at=None).update(ask_at=timezone.now())
        arriving.fetch_wishes()
    dune.refresh_from_db()
    assert (dune.ask_at, dune.ask_tries) == (None, 5)


def test_a_wish_removed_meanwhile_leaves_no_files(wished, later, web, picture, settings, monkeypatch):
    web.answers |= {"covers.example": picture(), **BOOK}
    wished()
    fetch = covers.fetch
    monkeypatch.setattr(covers, "fetch", lambda *args, **more: (fetch(*args, **more), Wish.objects.all().delete())[0])
    later()
    assert not list(settings.MEDIA_ROOT.rglob("*.jpg"))


def test_one_that_came_before_its_picture_gets_it_in_the_collection(client, wished, xmas, shelf, web, picture):
    web.answers |= {"covers.example": Answer(b"", 503), **BOOK}
    dune = wished()
    web.answers["covers.example"] = picture()
    client.post(reverse("wish_got", args=[xmas.pk, dune.pk]), {"to": shelf.pk})
    assert shelf.items.get().cover
