"""Our own addresses and forms, asked with what none of our pages ever sends."""

import inspect
import re

import pytest
import requests
from django.db import transaction

from hoardstuff import asked, kept
from hoardstuff.inventory.models import Collection, CollectionType, Item, Place
from hoardstuff.lists.models import ListEntry, ThingList
from hoardstuff.urls import urlpatterns
from hoardstuff.wishes.models import Wish, WishList

ASKED = re.compile(
    r"""(?:GET|POST|asked|data)(?:\.get\(|\.getlist\(|\[)"(\w+)"|"""
    r""""(\w+)" (?:not )?in (?:request|asked)"""
)
PART = re.compile(r"<(?:(\w+):)?(\w+)>")
WORDS = {"service": "discogs", "kind": "postgres", "name": "x.jpg", "uid": "MQ", "language": "en"}
ODD = ["a\0b", "9" * 20, "nan", "http://[", "javascript:alert(1)"]


@pytest.fixture
def world(people, family):
    """Something at most addresses, all of Alex, who runs the server."""
    alex = people["alex"]
    box = Place.objects.create(name="Box", user=alex)
    shelf = Collection.objects.create(
        owner=alex, name="Books", type=CollectionType.objects.get(slug="books"), public_token="open"
    )
    book = Item.objects.create(collection=shelf, title="Mort", series="Discworld", added_by=alex, place=box, copies=2)
    best = ThingList.objects.create(owner=alex, name="Best", public_token="open")
    ListEntry.objects.create(list=best, item=book)
    wanted = WishList.objects.create(owner=alex, name="Christmas", public_token="open")
    wish = Wish.objects.create(list=wanted, title="Sourcery")
    return {
        "items": book.pk, "collections": shelf.pk, "lists": best.pk, "wishes": wanted.pk, "places": box.pk,
        "groups": family.pk, "people": people["sam"].pk, "types": shelf.type_id, "item": book.pk, "wish": wish.pk,
        "code": box.code,
    }  # fmt: skip


def _addresses(world):
    """Each address, with the names of what its page may ask for."""
    for path in urlpatterns:
        route, page = str(path.pattern), inspect.getmodule(inspect.unwrap(path.callback))
        names = {one or other for one, other in ASKED.findall(inspect.getsource(page))}

        head = route.partition("/")[0]

        def value(found, head=head):
            kind, name = found.groups()
            if kind == "uuid":
                return "0" * 8 + "-0000" * 3 + "-" + "0" * 12
            if name == "pk":
                return str(world.get(head, 1))
            return str(world.get(name, 1)) if kind == "int" or name == "code" else WORDS.get(name, "open")

        # Signing out ends the test, and a backup waits for the transaction that the test is in.
        if path.name not in ("logout", "database", "backups"):
            yield route, "/" + PART.sub(value, route), {*names, "q", "page", "next"}


@pytest.fixture
def undone(client, people, monkeypatch):
    """Asks for a page and takes back what that changed. An error in the page is raised here."""
    client.force_login(people["alex"])

    def refuse(*_args, **_more):
        raise requests.ConnectionError("tests don't use the network")

    monkeypatch.setattr(requests, "request", refuse)
    monkeypatch.setattr(requests, "post", refuse)

    def ask(method, address, given=None):
        try:
            with transaction.atomic():
                answer = getattr(client, method)(address, given or {})
                transaction.set_rollback(True)
        finally:
            kept.clear()
        return answer

    return ask


@pytest.mark.parametrize("odd", ODD, ids=lambda odd: ascii(odd)[1:12])
def test_no_page_breaks_on_an_odd_value(world, undone, odd):
    for route, address, names in _addresses(world):
        for method in ("get", "post"):
            answer = undone(method, address, dict.fromkeys(sorted(names), odd))
            assert answer.status_code < 500, route
            if "\0" in odd:
                assert 400 <= answer.status_code < 500, route
            if "javascript" in odd and "html" in answer.get("Content-Type", ""):
                assert not re.search(r"""(?:href|src|action)=["']?javascript""", answer.text), route


def test_no_page_breaks_on_an_odd_address(world, undone):
    for route, _address, _names in _addresses(world):
        for whole, text in (("9" * 400, "a%00b"), ("9" * 20, "%ED%A0%80"), ("0", "%2e%2e")):

            def odd(found, whole=whole, text=text):
                if found[1] in ("uuid", "slug"):
                    return "0" * 8 + "-0000" * 3 + "-" + "0" * 12
                return whole if found[1] == "int" else text

            for method in ("get", "post") if "<" in route else ():
                assert undone(method, "/" + PART.sub(odd, route)).status_code < 500, route


@pytest.mark.django_db
def test_where_next_leads(rf):
    """Anything but an address of ours would be taken for the name of a page, or lead away."""
    for odd in ("nan", "//evil.example", "https://evil.example", "javascript:alert(1)", ""):
        assert asked.after(rf.get("/", {"next": odd})) == ""
    assert asked.after(rf.get("/", {"next": "/items/1/"})) == "/items/1/"
    assert asked.after(rf.get("/", {"next": "http://testserver/items/1/"})) == ""
    assert asked.numbers(["1", "x", "1", "9" * 5000, "2", "-3"]) == [1, 2]
