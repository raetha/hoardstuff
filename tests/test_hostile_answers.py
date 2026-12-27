"""Services that were broken into, and answer with something else than they should."""

import copy
import json
import socket
from datetime import date, datetime
from decimal import Decimal
from importlib import import_module

import hoardstuff_service_open_library as open_library
import hoardstuff_service_wikidata as wikidata
import pytest
import requests
from django.core.cache import cache
from django.urls import reverse

from hoardstuff import lookup
from hoardstuff.connections.models import Connection
from hoardstuff.importing import read
from hoardstuff.inventory import details
from hoardstuff.lookup import Candidate, Member, WholeSeries, doubt, http
from hoardstuff.lookup.comics import read as read_comic
from hoardstuff.plugins import Record, ServiceError, Status, web
from hoardstuff.plugins.files import whole
from hoardstuff.plugins.looking import Worth
from hoardstuff.tracking import syncing
from hoardstuff.tracking.models import Link

from .conftest import Answer
from .test_lookup import ISBN, OPEN_LIBRARY

ODD = [
    "a\0b", "a\ud800b", "javascript:alert(1)", "http://192.168.1.1/", "x" * 70_000, "9" * 5000, None, True, -5,
    10**30, 1e300, [[["a"]]], {"a": {}}, [], {}, "",
]  # fmt: skip


def _places(found, path=()):
    """Where every value in an answer is."""
    if path:
        yield path
    inside = found.items() if isinstance(found, dict) else enumerate(found) if isinstance(found, list) else ()
    for name, value in inside:
        yield from _places(value, (*path, name))


def _with(found, path, value):
    found = part = copy.deepcopy(found)
    for name in path[:-1]:
        part = part[name]
    part[path[-1]] = value
    return found


@pytest.mark.parametrize("odd", ODD, ids=range(len(ODD)))
def test_a_book_is_found_and_added_whatever_the_answer(client, people, shelf, web, picture, odd):
    """Or the page says that the source sent something it can't read."""
    client.force_login(people["robin"])
    web.answers["covers.example"] = picture()
    for path in _places(OPEN_LIBRARY):
        cache.clear()
        web.answers["openlibrary.org/api/books"] = _with(OPEN_LIBRARY, path, odd)
        page = client.get(reverse("item_find", args=[shelf.pk]), {"q": ISBN}, headers={"X-Fragment": "1"})
        assert page.status_code == 200 and 'href="javascript' not in page.text and 'src="http:' not in page.text, path
        for found in page.context["result"].candidates[:1]:
            assert found.title
            added = client.post(reverse("item_quick_add", args=[shelf.pk]), {"candidate": found.signed})
            assert added.status_code < 400, path
            for item in shelf.items.all():
                page = client.get(item.href)
                assert page.status_code == 200 and 'href="javascript' not in page.text, path
                item.delete()


# ---- the check that everything goes through


def test_json_that_is_made_to_do_harm():
    for body in (b"[" * 200_000, b"[1e999, NaN]", b"[Infinity]", b"[" + b"[]," * 1_500_000 + b"1]", b"9" * 5000):
        with pytest.raises(ValueError):
            doubt.loads(body)
    assert doubt.loads(b'{"a\\u0000": ["b\\ud800c", 1e999, 12345678901234567890, 7]}') == {"a": ["bc", None, None, 7]}
    assert len(doubt.loads(json.dumps("x" * 100_000).encode())) == doubt.LONGEST


def test_addresses_are_on_the_web():
    for bad in (
        "javascript:alert(1)", "data:text/html,x", "//evil.example", "https://", "https://[", " https://a.example",
        "https://a.example/\nb", "https://a.example/" + "x" * 500, None, 5, ["https://a.example"],
    ):  # fmt: skip
        assert doubt.address(bad) == ""
    assert doubt.address("http://a.example/1") and not doubt.address("http://a.example/1", ("https",))


def test_a_candidate_is_made_to_fit():
    found = doubt.candidate(
        Candidate(
            ["no"], "x", source_id=7, maker="M\0", year=10**9, data={"a": float("nan"), "b": ["1", 2, {}, "\0"]},
            cover_url="http://a.example/", source_url="javascript:x", exact="yes", platforms={"NES": "1985"},
            extends=[{"title": "Base", "source_id": 5}, "odd"],
        )
    )  # fmt: skip
    assert (found.title, found.source_id, found.maker, found.year) == ("", "7", "M", None)
    assert found.data == {"b": ["1", "2"]} and found.platforms == {"NES": None} and found.exact is False
    assert found.cover_url == found.source_url == ""
    assert found.extends == [{"title": "Base", "source_id": "5"}]
    assert doubt.candidates([found]) == []
    assert len(doubt.candidates(Candidate("a", "x") for _ in range(10**5))) == doubt.MOST_FOUND


def test_a_series_a_price_and_seasons_are_made_to_fit():
    odd = [
        Member(None),
        Member("A", number="9" * 5000, date="2020-13-77x", cover_url="data:x"),
        Member("B", date="soon"),
    ]
    found = doubt.series(WholeSeries("S", odd)).tidy()
    assert [(one.title, len(one.number), one.date, one.cover_url) for one in found.members] == [
        ("A", 40, "2020-13-77", ""), ("B", 0, "", ""),
    ]  # fmt: skip
    for amount in (Decimal("NaN"), Decimal("Infinity"), Decimal(-1), "5", None):
        assert doubt.worth(Worth(amount, "EUR")) is None
    assert doubt.worth(Worth(Decimal(5), "<b>")) is None
    assert doubt.worth(Worth(Decimal(5), "EUR", url="javascript:x")).url == ""
    assert doubt.seasons({1: 2020, "x": 1, -4: 1, 2: "soon"}) == {1: 2020, 2: None}
    show = Candidate("Show", "wikidata", data={"season_count": 10**12})
    assert len(wikidata.Wikidata().seasons(show)) <= 200


def test_a_record_is_made_to_fit():
    found = doubt.record(
        Record(
            "T\0", copies=10**9, year="1999", pages_read=2**40, seconds_heard=-1, rating=Decimal(900), status="odd",
            price=Decimal("Infinity"), acquired_on=datetime(2020, 1, 2), ids={"tmdb": "../../x", "imdb": "tt1", "x": 5},
            tags=["a", {}, "a\ud800"], owned="yes", read_count=10**9, notes="n" * 100_000,
        )
    )  # fmt: skip
    assert (found.title, found.copies, found.year, found.pages_read, found.seconds_heard) == ("T", 1, None, None, None)
    assert (found.rating, found.status, found.price, found.owned, found.read_count) == (None, None, None, None, 0)
    assert found.acquired_on == date(2020, 1, 2) and found.ids == {"imdb": "tt1", "x": "5"}
    assert found.tags == ["a", "a"] and len(found.notes) == 100_000
    assert doubt.record(Record("T", status=Status.READ, copies=3)).copies == 3


# ---- patterns, which a long text can keep busy for minutes


def test_long_texts_are_quick():
    for text in ("#" * 100_000, " " * 100_000, "; " * 50_000, "\n" * 100_000, ", 1" * 30_000):
        open_library._series(text)
        read_comic(text)
        details.split(text)
        read(f"Title,Author\n(((({text.replace(chr(10), ' ')},b".encode(), "books")
    assert details.split("King, Jr., Smith; Doe") == ["King, Jr.", "Smith", "Doe"]
    assert whole("9" * 5000) is None and whole("1,234 pages") == 1234


# ---- where an answer sends us


@pytest.fixture
def sent(monkeypatch, db):
    """What was asked, of whom and with what, from services that send us on."""
    asked, answers = [], {}

    def get(url, headers=None, **_more):
        asked.append((url, headers))
        return answers[url]

    def look(host, *_args, **_more):
        return [(0, 0, 0, "", ("192.168.1.1" if "router" in host else "93.184.216.34", 443))]

    monkeypatch.setattr(requests, "get", get)
    monkeypatch.setattr(socket, "getaddrinfo", look)
    get.asked, get.answers = asked, answers
    return get


def test_a_key_stays_with_its_service_when_that_sends_us_on(sent):
    sent.answers["https://a.example/1"] = Answer(b"", 302, {"Location": "/2"})
    sent.answers["https://a.example/2"] = Answer(b"", 302, {"Location": "http://b.example/3"})
    sent.answers["https://b.example/3"] = Answer(b"found")
    assert http.fetch("A", "https://a.example/1", headers={"Authorization": "secret"}) == b"found"
    assert [(url, "Authorization" in headers) for url, headers in sent.asked] == [
        ("https://a.example/1", True), ("https://a.example/2", True), ("https://b.example/3", False),
    ]  # fmt: skip


@pytest.mark.parametrize(
    "where", ["https://router.example/", "https://a.example:8443/", "file:///etc/passwd", "http://["]
)
def test_no_service_sends_us_into_our_own_network(sent, where):
    sent.answers["https://a.example/1"] = Answer(b"", 302, {"Location": where})
    with pytest.raises(lookup.SourceError):
        http.fetch("A", "https://a.example/1")
    assert len(sent.asked) == 1


def test_it_stops_when_sent_round_in_circles(sent):
    sent.answers["https://a.example/1"] = Answer(b"", 302, {"Location": "https://a.example/1"})
    with pytest.raises(lookup.SourceError):
        http.fetch("A", "https://a.example/1")
    assert len(sent.asked) == 5


# ---- lists that never end


def test_a_list_in_pages_that_never_ends_is_given_up(monkeypatch, db):
    monkeypatch.setattr(requests, "request", lambda *_args, **_more: Answer({"more": "x" * 1000}))
    with web.at_most(60, 10_000), pytest.raises(ServiceError):
        while True:
            web.ask("A", "https://a.example/")
    with web.at_most(-1, 10_000), pytest.raises(ServiceError):
        web.ask("A", "https://a.example/")
    assert web.ask("A", "https://a.example/")  # and only there


def test_what_an_account_holds_is_cut_off_somewhere(people, shelf, monkeypatch):
    class Endless:
        key, name, kinds, sends, pushes, signin = "endless", "Endless", ("books",), "progress", False, None
        knows_owned = says_all = every_read = True
        whole_stars = pulls = True

        def can(self, _how):
            return False

        def check(self, _account):
            return "robin"

        def pull(self, _account):
            number = 0
            while True:
                number += 1
                yield Record(f"Book {number}", source_id=str(number), owned=True)

    monkeypatch.setattr(syncing, "LIST_THINGS", 50)
    held = Connection.objects.create(service="endless", user=people["robin"], secret="x")
    link = Link.objects.create(connection=held)
    link.synced.create(collection=shelf, add="owned")
    syncing.Turn(link, Endless(), 10**12).run()
    assert shelf.items.count() == 50


# ---- the list of cards


def test_a_list_of_cards_that_says_it_is_longer_than_it_is():
    Known = import_module("hoardstuff_plugin_card_scanning.known").Known
    packed = Known([1, 2], ["a", "b"], [("scryfall", 2)]).pack()
    assert Known.unpack(packed).numbers == ["a", "b"]
    for bad in (packed.replace(b"2]]", b"999999999999]]"), packed + b"\n" * 1000, packed.replace(b"2]]", b"-2]]")):
        with pytest.raises(ValueError):
            Known.unpack(bad)
