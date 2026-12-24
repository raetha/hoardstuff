"""Links to a thing's own page at Amazon: where its number comes from, and when only a search is left."""

import re

import pytest
from django.urls import reverse

from hoardstuff import lookup, siteconfig
from hoardstuff.inventory import amazon, identifiers
from hoardstuff.inventory.models import CollectionType
from hoardstuff.lookup import Candidate
from hoardstuff.wishes import keeping, stores
from hoardstuff.wishes.models import Wish, WishLink, WishList

from .test_lookup import MUSICBRAINZ, MUSICBRAINZ_ONE, SHOP, TMDB_MOVIE, TMDB_SEARCH, UPC

ASIN = "B00005JLXH"
US = "www.amazon.com"


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        (f"https://www.amazon.co.uk/Dune-Frank-Herbert/dp/{ASIN}/ref=sr_1?tag=me-21", f"amazon.co.uk/dp/{ASIN}"),
        (f"https://amazon.de/gp/product/{ASIN}?psc=1", f"amazon.de/dp/{ASIN}"),
        (f"m.amazon.com.au/gp/aw/d/{ASIN.lower()}", f"amazon.com.au/dp/{ASIN}"),
        (f"amazon.com/dp/{ASIN}", f"amazon.com/dp/{ASIN}"),
        (f" {ASIN.lower()} ", ASIN),
        ("https://www.amazon.com/dp/055357342X", "amazon.com/dp/055357342X"),
        ("https://www.amazon.com/s?k=dune", ""),
        (f"https://www.amazon.com/s?k=/dp/{ASIN}", ""),
        (f"https://www.amazon.com.evil.example/dp/{ASIN}", ""),
        (f"https://amazon.xyz/dp/{ASIN}", ""),
        (f"javascript://amazon.com/dp/{ASIN}", ""),
        ("https://a.co/d/abc1234", ""),
        ("http://[broken/dp/B00005JLXH", ""),
        ("Dune", ""),
        ("", ""),
    ],
)  # fmt: skip
def test_what_is_kept_of_an_address(text, kept):
    assert amazon.parse(text) == kept
    assert amazon.parse(kept) == kept


def test_the_shorter_isbn():
    assert identifiers.isbn10("9780441013593") == "0441013597"
    assert identifiers.isbn10("9780553573428") == "055357342X"
    assert identifiers.parse("055357342X") == "9780553573428"
    assert identifiers.isbn10("9798640841732") == identifiers.isbn10(UPC) == identifiers.isbn10("") == ""


@pytest.mark.parametrize(
    ("kept", "identifier", "made_as", "site", "page"),
    [
        # What someone chose comes first, wherever that is, also when the server leaves Amazon out.
        (f"amazon.de/dp/{ASIN}", "9780441013593", "", US, (f"https://www.amazon.de/dp/{ASIN}", True)),
        (f"amazon.de/dp/{ASIN}", "", "", "none", (f"https://www.amazon.de/dp/{ASIN}", True)),
        (ASIN, "9780441013593", "Paperback", US, ("https://www.amazon.com/dp/0441013597", True)),
        (ASIN, "9780441013593", "Ebook", US, (f"https://www.amazon.com/dp/{ASIN}", False)),
        (ASIN, UPC, "DVD", "amazon.co.uk", (f"https://www.amazon.co.uk/dp/{ASIN}", False)),
        (ASIN, "9780441013593", "", "none", None),
        ("", "9780441013593", "Audiobook", US, None),
        ("", UPC, None, US, None),
    ],
)
def test_which_page_it_is(kept, identifier, made_as, site, page):
    found = amazon.page(kept, identifier, made_as, site)
    assert (found and (found.url, found.sure)) == page


# ---- where the number comes from


@pytest.mark.django_db
def test_musicbrainz_knows_it_for_an_album(web):
    web.answers["ws/2/release/b84ee12a"] = {**MUSICBRAINZ_ONE, "asin": ASIN}
    web.answers["ws/2/release"] = MUSICBRAINZ
    assert lookup.enrich(lookup.find("music", UPC).candidates[0]).amazon == ASIN


@pytest.mark.django_db
def test_a_scanned_film_gets_the_number_of_the_product(web, client, people):
    siteconfig.save("tmdb_key", "short-key")
    web.answers["upcitemdb.com"] = {"items": [{**SHOP["items"][0], "asin": ASIN}]}
    web.answers["search/multi"] = TMDB_SEARCH
    web.answers["movie/949"] = TMDB_MOVIE
    film = lookup.find("screen", UPC).candidates[0]
    shelf = people["robin"].collections.create(name="Films", type=CollectionType.objects.get(slug="dvds"))
    client.force_login(people["robin"])
    client.post(reverse("item_quick_add", args=[shelf.pk]), {"candidate": film.signed})
    item = shelf.items.get()
    assert item.amazon == ASIN and "amazon" not in item.edited
    page = client.get(item.href).text
    assert f'href="https://www.amazon.com/dp/{ASIN}"' in page and "https://www.amazon.com/s?k=Heat" in page


# ---- on a thing


def _edit(client, item, **said):
    page = client.get(reverse("item_edit", args=[item.pk]))
    form = page.context["form"]
    data = {name: form[name].value() for name in form.fields if form[name].value() not in (None, False)}
    return client.post(reverse("item_edit", args=[item.pk]), {**data, **said})


def test_a_book_links_to_its_page(client, people, book):
    client.force_login(people["robin"])
    page = client.get(book.href).text
    assert 'href="https://www.amazon.com/dp/0261102214"' in page and "amazon.com/s?" not in page
    siteconfig.save("amazon_site", "none")
    assert "amazon" not in client.get(book.href).text.lower()


def test_someone_can_say_which_page(client, people, book):
    client.force_login(people["robin"])
    refused = _edit(client, book, amazon="https://amzn.to/3abc")
    assert "short link" in refused.text
    _edit(client, book, amazon=f"https://www.amazon.co.uk/x/dp/{ASIN}/ref=y?{'z' * 900}")
    book.refresh_from_db()
    assert book.amazon == f"amazon.co.uk/dp/{ASIN}" and "amazon" in book.edited
    assert f'href="https://www.amazon.co.uk/dp/{ASIN}"' in client.get(book.href).text
    siteconfig.save("amazon_site", "www.amazon.de")
    _edit(client, book, amazon=ASIN)
    book.refresh_from_db()
    assert book.amazon == f"amazon.de/dp/{ASIN}"


def test_saving_the_form_leaves_a_sources_number_alone(client, people, book):
    book.amazon, book.synced, book.source = ASIN, {"amazon": ASIN}, "openlibrary"
    book.save()
    client.force_login(people["robin"])
    _edit(client, book, title="Hobbit")
    book.refresh_from_db()
    assert (book.title, book.amazon) == ("Hobbit", ASIN) and "amazon" not in book.edited


def test_the_public_page_has_no_link(client, book, shelf):
    shelf.public_token = "token"
    shelf.save()
    page = client.get(reverse("public_item", args=["token", book.pk])).text
    assert "The Hobbit" in page and "amazon" not in page.lower()


# ---- on a wish list


@pytest.fixture
def wishes(people):
    return WishList.objects.create(owner=people["robin"], name="Christmas", public_token="token")


def test_a_wish_links_to_its_page(client, wishes, people):
    books, music = (CollectionType.objects.get(slug=slug) for slug in ("books", "music"))
    wishes.wishes.create(type=books, title="Dune", identifier="9780441013593")
    page = client.get(reverse("public_wishes", args=["token"])).text
    assert re.search(r'class="btn" href="https://www.amazon.com/dp/0441013597"', page) and "amazon.com/s?" not in page
    album = wishes.wishes.create(
        type=music, title="Homogenic", found={"title": "Homogenic", "source": "x", "amazon": ASIN}
    )
    page, shops = stores.of_wish(album, "www.amazon.co.uk")
    assert page == f"https://www.amazon.co.uk/dp/{ASIN}" and shops[0].name == "Amazon"  # another country may differ
    page, shops = stores.of_wish(wishes.wishes.create(title="Socks"), US)
    assert page == "" and shops[0].url == "https://www.amazon.com/s?k=Socks"


def test_the_page_its_owner_chose_is_the_only_one(wishes, people, shelf):
    wish = wishes.wishes.create(type=shelf.type, title="Dune", identifier="9780441013593")
    link = WishLink.objects.create(wish=wish, url=f"https://www.amazon.co.uk/Dune/dp/{ASIN}?tag=me")
    page, shops = stores.of_wish(wish, US)
    assert page == "" and "Amazon" not in [shop.name for shop in shops]
    item = keeping.into(shelf, Wish.objects.get(pk=wish.pk), people["robin"])
    assert item.amazon == f"amazon.co.uk/dp/{ASIN}" and "amazon" in item.edited
    link.delete()
    wish = Wish.objects.get(pk=wish.pk)
    wish.found = Candidate("Dune", "openlibrary", amazon=ASIN).__dict__
    assert keeping.into(shelf, wish, people["robin"]).amazon == ASIN
