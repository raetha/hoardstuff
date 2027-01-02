"""Wish lists through the API, and that their owners learn nothing of gifts there either."""

import json

import pytest

from hoardstuff.inventory.models import CollectionType, Item
from hoardstuff.wishes import keeping, pages, prices
from hoardstuff.wishes.models import Gift, Wish, WishList

from .test_api import Program
from .test_api_changes import picture

pytestmark = pytest.mark.django_db


@pytest.fixture
def program(people):
    return Program(people["robin"], changes=True)


@pytest.fixture
def sams(people):
    return Program(people["sam"], changes=True)


@pytest.fixture
def xmas(people):
    found = WishList.objects.create(owner=people["robin"], name="Xmas")
    found.memberships.create(user=people["sam"])
    return found


@pytest.fixture
def dune(xmas):
    return Wish.objects.create(list=xmas, title="Dune", type=CollectionType.objects.get(slug="books"), count=2)


@pytest.fixture
def shop(monkeypatch):
    """A shop whose pages say what they sell."""
    asked = []

    def ask(url):
        asked.append(url)
        return pages.Page(title="Dune, paperback", shop="Corner Books", price=9, currency="EUR")

    monkeypatch.setattr(prices.pages, "ask", ask)
    return asked


def test_a_wish_from_the_list_to_the_shelf(program, shelf):
    found = program.send("POST", "wish-lists", {"name": "Birthday", "gifts": False}, status=201)["list"]
    at = f"wish-lists/{found['id']}"
    assert not found["gifts"] and program.get("wish-lists")["lists"] == [found]
    sent = {"title": "Dune", "type": "books", "year": 1965, "copies": 2, "most_wanted": True}
    wish = program.send("POST", f"{at}/wishes", sent, status=201)["wish"]
    assert {name: wish[name] for name in sent} == sent and wish["links"] == []
    found = program.send("PATCH", f"{at}/wishes/{wish['id']}", {"note": "Used", "was": {"note": "New"}}, status=409)
    assert found["now"] == {"note": ""}
    program.send("PATCH", f"{at}/wishes/{wish['id']}", {"note": "Used is fine"})
    found = program.send("POST", f"{at}/wishes/{wish['id']}/got", {"collection": shelf.pk})
    item = program.get(f"items/{found['item']}")
    assert (item["title"], item["copies"]) == ("Dune", 2)
    assert program.get(f"{at}/wishes")["total"] == 0 and program.get(f"{at}/wishes?got=true")["total"] == 1
    program.send("DELETE", f"{at}/wishes/{wish['id']}/got")
    assert program.get(at)["wishes"] == 1
    program.send("DELETE", f"{at}/wishes/{wish['id']}")
    program.send("PATCH", at, {"name": "Later"})
    program.send("DELETE", at)
    assert not WishList.objects.exists() and Item.objects.count() == 1


@pytest.mark.parametrize(
    ("sent", "part"),
    [({"title": " "}, "title"), ({"title": "x", "type": "nothing"}, "type"), ({"title": "x", "copies": 0}, "copies")],
)
def test_what_a_wish_cannot_be(program, xmas, sent, part):
    found = program.send("POST", f"wish-lists/{xmas.pk}/wishes", sent, status=422)
    assert list(found["fields"]) == [part] and not Wish.objects.exists()


def test_the_picture_of_a_wish(program, sams, xmas, dune, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    at = f"wish-lists/{xmas.pk}/wishes/{dune.pk}/picture"
    assert list(program.send("POST", at, {}, form=True, status=422)["fields"]) == ["picture"]
    cover = program.send("POST", at, {"picture": picture()}, form=True)["wish"]["cover"]
    answer = sams.browser.get(cover["medium"], headers=sams.headers)
    assert answer.status_code == 200 and answer["Content-Type"] == "image/jpeg"
    sams.send("DELETE", at, status=403)
    assert program.send("DELETE", at)["wish"]["cover"] is None


def test_where_to_buy_it(program, sams, xmas, dune, shop):
    at = f"wish-lists/{xmas.pk}/wishes"
    sent = {"url": "https://books.example.org/dune"}
    (link,) = program.send("POST", f"{at}/{dune.pk}/links", sent, status=201)["wish"]["links"]
    assert (link["name"], link["price"], link["currency"]) == ("Corner Books", 9, "EUR")
    wish = program.send("DELETE", f"{at}/{dune.pk}/links/{link['id']}")["wish"]
    assert wish["links"] == []
    wish = program.send("POST", f"{at}/from-shop", sent, status=201)["wish"]
    assert wish["title"] == "Dune, paperback" and len(wish["links"]) == 1
    sent = {"title": "Dune Messiah", "link": sent | {"price": 5}}
    (link,) = program.send("POST", at, sent, status=201)["wish"]["links"]
    assert (link["price"], link["currency"]) == (5, None)

    del shop[:]
    sams.send("POST", f"{at}/from-shop", {"url": "https://books.example.org/"}, status=403)
    assert list(program.send("POST", f"{at}/from-shop", {"url": "file:///etc"}, status=422)["fields"]) == ["url"]
    assert not shop


def test_a_shop_is_not_asked_while_others_wait(program, xmas, shop, monkeypatch):
    """Everything else waits for a transaction that saves, on SQLite, and a shop can take long."""
    from django.db import connection

    usual, inside = prices.pages.ask, len(connection.savepoint_ids)
    monkeypatch.setattr(
        prices.pages, "ask", lambda url: usual(url) if len(connection.savepoint_ids) == inside else pytest.fail()
    )
    headers = {"Idempotency-Key": "one"}
    for _again in range(2):
        sent = {"url": "https://books.example.org/dune"}
        program.send("POST", f"wish-lists/{xmas.pk}/wishes/from-shop", sent, status=201, **headers)
    assert Wish.objects.count() == 1


def test_others_look_and_give(program, sams, people, xmas, dune):
    at = f"wish-lists/{xmas.pk}"
    (found,) = sams.get("wish-lists")["lists"]
    assert found["owner"]["id"] == people["robin"].pk and "shared_with" not in found
    for method, rest, sent in (
        ("PATCH", "", {"name": "x"}),
        ("DELETE", "", None),
        ("POST", "/wishes", {"title": "x"}),
        ("PATCH", f"/wishes/{dune.pk}", {"title": "x"}),
        ("DELETE", f"/wishes/{dune.pk}", None),
        ("POST", f"/wishes/{dune.pk}/got", {"collection": None}),
    ):
        sams.send(method, f"{at}{rest}", sent, status=403)
    sams.get(f"{at}/wishes?got=true", status=403)
    Gift.objects.create(wish=dune, name="Aunt Jo", key="k")
    sams.send("POST", f"{at}/wishes/{dune.pk}/gift")
    (wish,) = sams.get(f"{at}/wishes")["items"]
    assert wish["gifts"] == {"taken": 2, "left": 0, "yours": 1, "others": "Aunt Jo"}
    assert sams.send("POST", f"{at}/wishes/{dune.pk}/gift", status=422)["code"] == "refused"
    sams.send("DELETE", f"{at}/wishes/{dune.pk}/gift")
    sams.send("DELETE", f"{at}/wishes/{dune.pk}/gift", status=404)
    xmas.memberships.all().delete()
    sams.get(at, status=404)
    sams.send("POST", f"{at}/wishes/{dune.pk}/gift", status=404)


def test_the_owner_never_learns_of_a_gift(program, sams, xmas, dune):
    """Whatever they ask, the answer is the same with and without one."""
    at = f"wish-lists/{xmas.pk}"
    Wish.objects.update(note="x")

    def all_they_get():
        found = [program.get("wish-lists"), program.get(at), program.get(f"{at}/wishes"), program.get("summary")]
        found.append(program.send("PATCH", f"{at}/wishes/{dune.pk}", {"note": "x"}))
        found += [program.send(method, f"{at}/wishes/{dune.pk}/gift", status=403) for method in ("POST", "DELETE")]
        return json.dumps(found)

    before = all_they_get()
    sams.send("POST", f"{at}/wishes/{dune.pk}/gift")
    assert all_they_get() == before and "taken" not in before


def test_what_a_shop_says_is_kept_apart_until_it_is_saved(xmas, shop):
    assert keeping.look_at("https://books.example.org/dune").link.pk is None


def test_what_is_done_to_wishes_can_be_undone(program, people):
    wishes = WishList.objects.create(owner=people["robin"], name="Birthday")
    at = f"wish-lists/{wishes.pk}/wishes"
    made = program.send("POST", at, {"title": "A kite"}, status=201)
    here = f"{at}/{made['wish']['id']}"
    for method, address, sent in (
        ("PATCH", here, {"title": "A red kite"}),
        ("DELETE", here, None),
        ("POST", f"{here}/got", {"collection": None}),
    ):
        done = program.send(method, address, sent)
        (found,) = program.get("wish-lists")["lists"]
        assert found["wishes"] == (method == "PATCH")
        program.send("POST", f"changes/{done['change']}/undo")
        (wish,) = program.get(at)["items"]
        assert wish["title"] == "A kite"
    program.send("POST", f"changes/{made['change']}/undo")
    assert program.get(at)["items"] == []
