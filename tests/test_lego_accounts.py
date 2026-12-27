"""Rebrickable's and Brickset's answers here follow their documentation, cut down to what is read. Neither was tried
with a real account."""

import json
import re

import hoardstuff_service_rebrickable as rebrickable
import pytest
import requests
from django.utils import timezone

from hoardstuff import siteconfig
from hoardstuff.connections.models import Connection
from hoardstuff.importing.saving import Known
from hoardstuff.importing.spreadsheet import guess
from hoardstuff.inventory.models import Collection, CollectionType
from hoardstuff.plugins import Record
from hoardstuff.tracking import syncing
from hoardstuff.tracking.models import Link, OutsideId, Personal

from .conftest import Answer

NAMES = {"75192-1": "Millennium Falcon", "7965-1": "Millennium Falcon", "10294-1": "Titanic"}
SECRETS = ("hush hush", "tok-123", "hash-9", "my-key")


@pytest.fixture
def sets(people):
    return Collection.objects.create(owner=people["robin"], name="Bricks", type=CollectionType.objects.get(slug="lego"))


@pytest.fixture
def robin(client, people):
    client.force_login(people["robin"])
    return client


class AtRebrickable:
    def __init__(self):
        self.sets, self.sent = [], []

    def have(self, number, quantity=1, where=7):
        self.sets.append({
            "list_id": where, "quantity": quantity, "include_spares": True,
            "set": {"set_num": number, "name": NAMES[number], "year": 2017, "theme_id": 171, "num_parts": 7541},
        })  # fmt: skip

    def request(self, method, url, data=None, params=None, headers=None, **_):
        assert headers["Authorization"] == "key my-key"
        what = url.removeprefix("https://rebrickable.com/api/v3/users/")
        if what == "_token/":
            good = data == {"username": "robin", "password": "hush hush"}
            return Answer({"user_token": "tok-123"}, 201) if good else Answer({"detail": "No."}, 403)
        what = what.removeprefix("tok-123/")
        if method == "POST":
            self.sent.append((what, data))
            if data["set_num"] not in NAMES:
                return Answer({"detail": "Not found."}, 404)
            self.have(data["set_num"], data["quantity"], 5 if "/" not in what[:-1] else int(what.split("/")[1]))
            return Answer(self.sets[-1], 201)
        if what == "profile/":
            return Answer({"username": "robin-r"})
        if what == "setlists/":
            return Answer({"next": None, "results": [{"id": 5, "name": "Attic"}, {"id": 7, "name": "Shelf"}]})
        assert what == "sets/"
        if "set_num" in params:
            return Answer({"results": [one for one in self.sets if one["set"]["set_num"] == params["set_num"]]})
        page = params["page"]  # one on each
        return Answer({"next": "more" if page < len(self.sets) else None, "results": self.sets[page - 1 : page]})


class AtBrickset:
    def __init__(self):
        self.sets, self.changes, self.limit = {}, [], False

    def have(self, number, **mine):
        self.sets[number] = {
            "setID": len(self.sets) + 1, "number": number.partition("-")[0], "numberVariant": 1, "name": NAMES[number],
            "year": 2017, "theme": "Star Wars", "pieces": 7541, "barcode": {"EAN": "5702015869935"},
            "collection": mine,
        }  # fmt: skip

    def request(self, method, url, data=None, params=None, **_):
        # An address with a password in it could end up in the log of whoever passes it on.
        assert method == "POST" and not params and "?" not in url and data["apiKey"] == "my-key"
        what = url.removeprefix("https://brickset.com/api/v3.asmx/")
        if what == "login":
            if (data["username"], data["password"]) != ("robin b", "hush hush"):
                return Answer({"status": "error", "message": "Invalid username or password"})
            return Answer({"status": "success", "hash": "hash-9"})
        assert data["userHash"] == "hash-9"
        if what == "checkUserHash":
            return Answer({"status": "success"})
        if self.limit:
            return Answer({"status": "error", "message": "API limit exceeded"})
        asked = json.loads(data["params"])
        if what == "setCollection":
            found = next(one for one in self.sets.values() if one["setID"] == data["SetID"])
            self.changes.append((f"{found['number']}-1", asked))
            found["collection"] |= {"owned": True, **asked}
            return Answer({"status": "success"})
        if "setNumber" in asked:
            found = [self.sets[asked["setNumber"]]] if asked["setNumber"] in self.sets else []
        else:
            assert asked["owned"] == 1
            found = [one for one in self.sets.values() if one["collection"].get("owned")]
        return Answer({"status": "success", "matches": len(found), "sets": found})


@pytest.fixture
def theirs(monkeypatch):
    found = AtRebrickable()
    monkeypatch.setattr(requests, "request", found.request)
    monkeypatch.setattr(rebrickable.time, "sleep", lambda seconds: None)
    return found


@pytest.fixture
def bricks(monkeypatch):
    found = AtBrickset()
    monkeypatch.setattr(requests, "request", found.request)
    return found


def _linked(people, service, secret):
    held = Connection.objects.create(service=service, user=people["robin"], secret=secret)
    return Link.objects.create(connection=held, next_at=timezone.now())


def _sync(link):
    link.refresh_from_db()
    syncing.sync(link)
    link.refresh_from_db()
    assert not link.problem


# ---- linking


@pytest.mark.parametrize(
    ("service", "username", "kept", "name"),
    [
        ("rebrickable-collection", "robin", "my-key tok-123", "robin-r"),
        ("brickset-collection", "robin b", "my-key hash-9 robin b", "robin b"),
    ],
)
def test_a_password_is_used_once_and_not_kept(robin, sets, request, caplog, service, username, kept, name):
    request.getfixturevalue("theirs" if service.startswith("re") else "bricks")
    page = robin.get(f"/collections/{sets.pk}/sync/").text
    assert "Your password is used once" in page
    filled_in = {"for": sets.pk, "secret": " my-key ", "username": username, "password": "hush hush"}
    assert "Fill in your username" in robin.post(f"/linked/{service}/", filled_in | {"password": ""}, follow=True).text
    assert "Fill in the key" in robin.post(f"/linked/{service}/", filled_in | {"secret": ""}, follow=True).text
    wrong = robin.post(f"/linked/{service}/", filled_in | {"password": "nope"}, follow=True).text
    assert re.search("didn&#x27;t accept that|Invalid username or password", wrong) and "nope" not in wrong
    assert not Connection.objects.exists()
    seen = robin.post(f"/linked/{service}/", filled_in, follow=True).text
    held = Connection.objects.get()
    assert held.secret == kept and "hush" not in json.dumps(held.state)
    assert Link.objects.get().name == name and name in seen
    # What is there and not here is what people link it for.
    assert re.search(rf'<option value="owned" selected>|name="{service}-add" value="owned"[^>]* checked', seen)
    assert not any(secret in caplog.text for secret in SECRETS)


@pytest.mark.parametrize(
    ("setting", "service", "username", "kept"),
    [
        ("rebrickable_key", "rebrickable-collection", "robin", " tok-123"),
        ("brickset_key", "brickset-collection", "robin b", " hash-9 robin b"),
    ],
)
def test_the_servers_key_does_for_everyone(robin, people, sets, request, setting, service, username, kept):
    there = request.getfixturevalue("theirs" if service.startswith("re") else "bricks")
    page = f"/collections/{sets.pk}/sync/"
    part = f'<form method="post" action="/linked/{service}/"'
    assert "Whoever runs this server can set" in robin.get(page).text
    people["robin"].is_staff = True
    people["robin"].save()
    seen = robin.get(page).text
    assert f'<a href="/sources/#{setting.removesuffix("_key")}">Enter a key' in seen.split(part)[0]
    siteconfig.save(setting, "my-key")
    form = robin.get(page).text.split(part)[1].split("</form>")[0]
    # Only Brickset counts what is asked with a key, so only there may someone want their own.
    assert ("Use a key of your own" in form) == ('name="secret"' in form) == (setting == "brickset_key")
    filled_in = {"for": sets.pk, "username": username, "password": "hush hush"}
    wrong = robin.post(f"/linked/{service}/", filled_in | {"password": "nope"}, follow=True).text
    assert re.search("has to check its key|Invalid username or password", wrong)
    robin.post(f"/linked/{service}/", filled_in)
    link = Link.objects.get()
    assert link.connection.secret == kept and link.name.startswith("robin")
    there.have("10294-1", **({"owned": True} if setting == "brickset_key" else {}))
    link.synced.create(collection=sets, add="owned")
    _sync(link)
    assert [item.title for item in sets.items.all()] == ["Titanic"]
    siteconfig.save(setting, "")
    syncing.sync(link)
    link.refresh_from_db()
    assert link.stopped and "no longer has a key" in link.problem


def test_a_token_in_an_address_stays_out_of_the_log(theirs, people, sets, monkeypatch, caplog):
    link = _linked(people, "rebrickable-collection", "my-key tok-123")
    link.synced.create(collection=sets, add="owned")
    monkeypatch.setattr(requests, "request", lambda *_, **__: Answer({}, 500))
    syncing.sync(link)
    assert link.problem and "answered 500 to /api/v3/users/…/setlists/" in caplog.text
    assert "tok-123" not in caplog.text


# ---- Rebrickable


def test_sets_come_from_rebrickable_once(theirs, people, sets):
    mine = sets.items.create(title="Big Falcon", data={"set_number": "75192"})  # as the box says it
    theirs.have("75192-1")
    theirs.have("7965-1", quantity=2)
    link = _linked(people, "rebrickable-collection", "my-key tok-123")
    link.synced.create(collection=sets, add="owned", send=False)
    for _ in range(2):
        _sync(link)
    new = sets.items.exclude(pk=mine.pk).get()
    assert (new.title, new.copies, new.data["set_number"], new.data["pieces"]) == (
        "Millennium Falcon",
        2,
        "7965-1",
        7541,
    )
    assert OutsideId.objects.get(item=mine).remote_id == "75192-1" and not theirs.sent


def test_sets_go_to_the_list_of_their_collection(theirs, people, sets):
    theirs.have("7965-1", where=7)
    for number in ("10294-1", "7965", "99999"):
        sets.items.create(title=number, data={"set_number": number}, copies=2)
    sets.items.create(title="A bag of bricks")
    link = _linked(people, "rebrickable-collection", "my-key tok-123")
    link.synced.create(collection=sets, add="none", send=True, folder="5")
    for _ in range(2):
        _sync(link)
    assert sorted(theirs.sent, key=str) == [
        ("setlists/5/sets/", {"set_num": "10294-1", "quantity": 2}),
        ("setlists/5/sets/", {"set_num": "99999-1", "quantity": 2}),
    ]
    assert link.connection.state["folders"] == {"5": "Attic", "7": "Shelf"}


# ---- Brickset


def test_brickset_both_ways(bricks, people, sets):
    bricks.have("75192-1", owned=True, qtyOwned=2, rating=4, notes="From Ann")
    bricks.have("7965-1", wanted=True)  # which isn't having it
    bricks.have("10294-1")
    ship = sets.items.create(title="Titanic", data={"set_number": "10294-1"}, copies=3)
    Personal.objects.create(item=ship, user=people["robin"], rating=5)
    link = _linked(people, "brickset-collection", "my-key hash-9 robin b")
    link.synced.create(collection=sets, add="owned", send=True)
    for _ in range(3):
        _sync(link)
    falcon = sets.items.exclude(pk=ship.pk).get()
    assert (falcon.copies, falcon.notes, falcon.maker, falcon.identifier) == (
        2,
        "From Ann",
        "Star Wars",
        "5702015869935",
    )
    assert falcon.personal.get().rating == 4
    assert bricks.changes == [("10294-1", {"own": 1, "qtyOwned": 3, "rating": 5})]
    Personal.objects.filter(item=falcon).update(rating=2)
    _sync(link)
    assert bricks.changes[1:] == [("75192-1", {"rating": 2})]


def test_brickset_is_left_alone_once_its_day_is_used_up(bricks, people, sets):
    link = _linked(people, "brickset-collection", "my-key hash-9 robin b")
    link.synced.create(collection=sets, add="owned")
    bricks.limit = True
    _sync(link)
    assert (link.next_at - timezone.now()).total_seconds() > 5 * 60 * 60


# ---- telling sets apart


def test_two_sets_of_one_name_are_two(sets, people):
    old = sets.items.create(title="Millennium Falcon", maker="Star Wars", data={"set_number": "7965"})

    def known(number):
        record = Record(title="Millennium Falcon", maker="Star Wars", data={"set_number": number}, owned=True)
        return Known(sets, whose=people["robin"]).take("spreadsheet", record)

    assert known("75192-1") is None and known("7965-1") == old


def test_columns_of_a_set_list():
    assert guess(["Number", "Set name", "Theme", "Pieces", "Minifigs", "Qty owned"], "lego") == {
        "Number": "data.set_number", "Set name": "title", "Theme": "maker", "Pieces": "data.pieces",
        "Minifigs": "data.minifigs", "Qty owned": "copies",
    }  # fmt: skip
