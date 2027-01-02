"""Scanning what has no collection yet: a photo of the thing itself, what is needed for it, and waiting for that."""

import json
from datetime import timedelta
from importlib import import_module

import numpy as np
import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from hoardstuff import packages
from hoardstuff.accounts import addresses
from hoardstuff.inventory import covers
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.market import catalog, listing
from hoardstuff.packages import checking, releasing
from hoardstuff.plugins import running
from hoardstuff.scans import waiting
from hoardstuff.scans.models import Scan
from hoardstuff.seeing import naming

from .test_lookup import ISBN, OPEN_LIBRARY, UPC

PAGE = "/scan/add/"
TABLE = {"items": [{"title": "Oak side table", "brand": "Acme", "category": "Furniture > Tables > End Tables"}]}


@pytest.fixture
def sees(monkeypatch):
    """A model that says what it is told to."""
    says = ["Painting"]
    monkeypatch.setattr(naming, "can", lambda: True)
    monkeypatch.setattr(naming, "what_is", lambda photo: list(says))
    return says


@pytest.fixture
def without(db):
    def off(*slugs):
        CollectionType.objects.filter(slug__in=slugs).update(offered=False)

    return off


def photo(client, picture):
    return client.post(PAGE, {"photo": SimpleUploadedFile("it.png", picture(), "image/png")})


def answer(page):
    return page.context["answer"]


def collection(owner, slug, name="Mine"):
    return Collection.objects.create(owner=owner, name=name, type=CollectionType.objects.get(slug=slug))


# ---- the first page


def test_the_first_page_leads_to_the_scanner(robin):
    assert 'href="/scan/add/">Add item</a>' in robin.get("/").text


# ---- a photo


def test_a_photo_finds_its_collection_and_stays_with_the_thing(robin, people, picture, sees):
    art, _books = collection(people["robin"], "art"), collection(people["robin"], "books", "Books")
    page = photo(robin, picture)
    found, scan = answer(page), Scan.objects.get()
    assert found.says == "This looks like: Painting."
    assert ([one.pk for one in found.likely], [one.name for one in found.others]) == ([art.pk], ["Books"])
    assert robin.get(f"/scan/add/photo/{scan.pk}/").status_code == 200
    address = f"/collections/{art.pk}/add/form/"
    assert f"{address}?scan={scan.pk}" in page.text
    form = robin.get(f"{address}?scan={scan.pk}")
    assert f'name="scan" value="{scan.pk}"' in form.text
    robin.post(address, {"save": "1", "scan": scan.pk, "title": "The turtle", "copies": "1"})
    item = Item.objects.get()
    assert item.title == "The turtle" and item.cover and item.pictures.count() == 1
    assert not Scan.objects.exists() and default_storage.exists(covers.path(item.cover))


def test_nobody_else_gets_the_photo(robin, people, picture, sees, client):
    photo(robin, picture)
    scan = Scan.objects.get()
    client.force_login(people["sam"])
    assert client.get(f"/scan/add/photo/{scan.pk}/").status_code == 404
    assert client.get(f"{PAGE}?scan={scan.pk}").status_code == 404
    assert client.post(PAGE, {"drop": scan.pk}).status_code == 404
    theirs = collection(people["sam"], "art")
    typed = {"save": "1", "scan": scan.pk, "title": "Mine now", "copies": "1"}
    client.post(f"/collections/{theirs.pk}/add/form/", typed)
    assert not Item.objects.get().cover and Scan.objects.exists()


def test_what_is_not_clear_can_go_anywhere(robin, people, picture, sees):
    collection(people["robin"], "books", "Books")
    sees.clear()
    found = answer(photo(robin, picture))
    assert found.says == "It isn't clear what this is." and [one.name for one in found.others] == ["Books"]


def test_a_photo_needs_the_model(robin, picture):
    page = photo(robin, picture)
    assert answer(page).kind == "problem" and not Scan.objects.exists()
    assert "No barcode?" not in robin.get(PAGE).text


@pytest.mark.parametrize("body", [b"no picture", b""])
def test_a_file_that_is_no_picture_is_refused(robin, sees, body):
    page = robin.post(PAGE, {"photo": SimpleUploadedFile("it.png", body, "image/png")})
    assert answer(page).kind == "problem" and not Scan.objects.exists()


def test_a_photo_that_nobody_kept_goes_after_a_day(robin, people, picture, sees, django_capture_on_commit_callbacks):
    photo(robin, picture)
    old, kept = Scan.objects.get(), Scan.objects.create(person=people["robin"], code=UPC, kept=True)
    waiting.clear_photos()
    assert Scan.objects.count() == 2
    Scan.objects.update(added_at=timezone.now() - timedelta(days=2))
    with django_capture_on_commit_callbacks(execute=True):
        waiting.clear_photos()
    assert list(Scan.objects.all()) == [kept] and not default_storage.exists(covers.path(old.photo))


def test_every_type_names_things_that_are_known():
    known = set(running.sight().feature.things())
    named = {one.key: set(one.spec.get("looks_like", ())) for one in packages.COLLECTIONS}
    assert all(things and things <= known for things in named.values()), named
    assert naming.kinds_of(["Lamp", "Painting", "Shoes"]) == ["furniture", "art"]


@pytest.mark.parametrize("size", ["siglip2-b32-256", "siglip2-b16-256", "siglip2-so400m16-256"])
def test_a_thing_is_told_by_what_it_is_most_like(size):
    things = import_module("hoardstuff_plugin_picture_keywords.things")
    sight = running.sight().feature
    namer = sight.namer_of(size)
    assert namer.keys == [key for key, _text in things.ASKED], "run scripts/make_things.py"
    coin = namer.said[namer.keys.index("Coin")]
    chances = sight.name_thing(size, coin / np.linalg.norm(coin))
    assert next(iter(chances)) == "Coin" and sum(chances.values()) == pytest.approx(1)
    assert sight.shown("Coin") == "Coin"


# ---- what is needed for it


def test_a_collection_is_started_and_the_scan_goes_on(robin, people, web):
    web.answers["openlibrary.org"] = OPEN_LIBRARY
    page = robin.get(f"{PAGE}?q={ISBN}")
    address = f"/collections/new/?type=books&amp;q={ISBN}"
    assert address in page.text and [one.slug for one in answer(page).start] == ["books"]
    address, books = address.replace("&amp;", "&"), CollectionType.objects.get(slug="books")
    wall = robin.get(address).context["form"].initial["wall"]
    made = robin.post(address, {"type": books.pk, "name": "Books", "wall": wall})
    assert made.url == f"{PAGE}?q={ISBN}"
    assert answer(robin.get(made.url)).says == "This goes in Books."


def test_an_administrator_turns_a_type_on_and_goes_on(robin, people, picture, sees, without):
    without("art")
    people["robin"].write(is_staff=True)
    page = photo(robin, picture)
    scan = Scan.objects.get()
    assert [one.key for one in answer(page).missing] == ["art"] and "Turn on Art" in page.text
    there = reverse("package", args=["art"])
    assert f"{there}?scan={scan.pk}" in page.text
    form = robin.get(there, {"scan": scan.pk})
    assert f'name="scan" value="{scan.pk}"' in form.text
    done = robin.post(reverse("package_change", args=["art"]), {"do": "on", "scan": scan.pk})
    assert done.url == f"{PAGE}?scan={scan.pk}"
    assert [one.slug for one in answer(robin.get(done.url)).start] == ["art"]


def test_others_ask_for_it_and_hear_when_it_came(robin, people, web, without, client):
    web.answers["upcitemdb.com"] = TABLE
    without("furniture")
    page = robin.post(PAGE, {"q": UPC})
    assert [one.key for one in answer(page).missing] == ["furniture"]
    assert "Ask for Furniture" in page.text and "Turn on Furniture" not in page.text
    robin.post(PAGE, {"ask": "furniture", "code": UPC, "name": answer(page).name})
    robin.post(PAGE, {"ask": "furniture", "code": UPC, "name": answer(page).name})  # again is no second time
    scan = Scan.objects.get()
    assert (scan.code, scan.name, scan.wants, scan.asked, scan.kept) == (UPC, "Oak side table", "furniture", True, True)
    assert (
        "An administrator is asked for its type." in robin.get(PAGE).text and "Ready to add" not in robin.get("/").text
    )

    people["sam"].write(is_staff=True)
    client.force_login(people["sam"])
    assert "Robin would like Furniture" in client.get("/").text
    CollectionType.objects.filter(slug="furniture").update(offered=True)
    assert "would like Furniture" not in client.get("/").text
    client.force_login(people["robin"])
    assert "Oak side table" in client.get("/").text and "You can add it now." in client.get(PAGE).text
    assert [one.slug for one in answer(client.get(f"{PAGE}?scan={scan.pk}")).start] == ["furniture"]


def test_administrators_get_one_email_each(robin, people, without, outbox):
    without("furniture")
    for name in ("robin", "sam", "alex"):
        addresses.confirm(people[name], f"{name}@example.org")
    people["sam"].write(is_staff=True)
    for code in (UPC, ISBN):
        robin.post(PAGE, {"ask": "furniture", "code": code, "name": ""})
    assert sorted(mail.to[0] for mail in outbox) == ["alex@example.org", "sam@example.org"]  # both run it
    assert outbox[0].subject == "Robin would like to keep Furniture in HoardStuff"
    assert reverse("package", args=["furniture"]) in outbox[0].body


def test_an_administrator_can_say_not_now(robin, people):
    Scan.objects.create(person=people["sam"], code=UPC, wants="furniture", asked=True, kept=True)
    CollectionType.objects.filter(slug="furniture").update(offered=False)
    assert (
        "would like" not in robin.get("/").text
        and robin.post("/scan/refuse/", {"type": "furniture"}).status_code != 302
    )
    people["robin"].write(is_staff=True)
    assert "would like Furniture" in robin.get("/").text
    robin.post("/scan/refuse/", {"type": "furniture"})
    assert "would like" not in robin.get("/").text and Scan.objects.get().kept


def test_what_is_added_waits_no_longer(robin, people, web, shelf):
    web.answers["openlibrary.org"] = OPEN_LIBRARY
    Scan.objects.create(person=people["robin"], code=ISBN, kept=True)
    other = Scan.objects.create(person=people["sam"], code=ISBN, kept=True)
    robin.post(PAGE, {"q": ISBN})
    assert list(Scan.objects.all()) == [other]


def test_only_so_many_wait(people, monkeypatch):
    monkeypatch.setattr(waiting, "MOST", 2)
    for code in ("1", "2", "3", "3"):
        waiting.keep(people["robin"], code=code)
    assert [one.code for one in people["robin"].scans.all()] == ["3", "2"]


# ---- types that are only in the marketplace


def test_the_marketplaces_list_says_what_its_types_are_for(db, monkeypatch):
    spec = {
        "package": "teapots", "version": "1.0.0", "name": "Teapots", "about": "Teapots and their lids.",
        "lookup": "teapots", "sold_as": {"words": ["teapot"]}, "looks_like": ["Pottery or glass"], "fields": [],
    }  # fmt: skip
    shown = releasing._shown("collections", spec)
    assert "fields" not in shown
    newest = listing.Version("1.0.0", "https://example.org", 1)
    later = listing.Listed("collections", shown | {"package": "pots"}, (listing.Version("1.0.0", "", 1, "99.0.0"),))
    there = listing.Listing(1, "", {"teapots": listing.Listed("collections", shown, (newest,)), "pots": later})
    monkeypatch.setattr(listing, "latest", lambda: there)
    assert [one.key for one in catalog.missing_for([], ("Acme Brown teapot", ""))] == ["teapots"]
    assert [one.key for one in catalog.missing_for([], things=["Pottery or glass"])] == ["teapots"]
    assert catalog.missing_for([], ("Acme toaster", "")) == []


@pytest.mark.parametrize("wrong", ["Coin", [], [1], [""]])
def test_what_a_type_looks_like_is_a_list_of_texts(wrong):
    spec = json.loads((packages.INCLUDED / "collections/coins/collection.json").read_text())
    assert not checking.problems(spec)
    assert any("looks_like" in one for one in checking.problems(spec | {"looks_like": wrong}))
