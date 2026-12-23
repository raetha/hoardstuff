"""Linked accounts: signing in, and keeping both sides in step."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from hoardstuff.connections.models import Connection
from hoardstuff.importing.models import Unfilled
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.plugins import Busy, DeviceSignIn, Plugin, Read, Record, SignInNeeded, Status
from hoardstuff.plugins.loading import loaded
from hoardstuff.plugins.signin import Pending, Tokens
from hoardstuff.tracking import accounts, syncing
from hoardstuff.tracking.models import Link, OutsideId, Personal


class Shelfie(Plugin):
    key, name, about, kinds = "shelfie", "Shelfie", "For tests.", ("books",)

    def __init__(self):
        self.books, self.sent, self.fails, self.unknown = {}, [], None, False

    def check(self, account):
        if account.secret == "wrong":
            raise SignInNeeded("That key doesn't work.")
        return "robin@shelfie"

    def pull(self, account):
        if self.fails:
            raise self.fails
        account.state["runs"] = account.state.get("runs", 0) + 1
        yield from self.books.values()

    def push(self, account, record):
        self.sent.append(record)
        if self.unknown:
            return ""
        record.source_id = record.source_id or f"new-{len(self.sent)}"
        self.books[record.source_id] = record
        return record.source_id


@pytest.fixture
def shelfie(monkeypatch):
    plugin = Shelfie()
    monkeypatch.setitem(loaded().plugins, "shelfie", plugin)
    return plugin


@pytest.fixture
def robin(client, people):
    client.force_login(people["robin"])
    return client


@pytest.fixture
def link(shelfie, people, shelf):
    held = Connection.objects.create(service="shelfie", user=people["robin"], secret="key")
    return Link.objects.create(connection=held, collection=shelf, next_at=timezone.now())


def there(number, **more):
    return Record(title="The Hobbit", identifier="9780261102217", source_id=number, **more)


def test_linking_with_a_key(robin, shelfie, shelf):
    assert "Shelfie" in robin.get("/linked/").text
    assert "That key doesn&#x27;t work." in robin.post("/linked/shelfie/", {"secret": "wrong"}, follow=True).text
    assert not Connection.objects.exists()
    seen = robin.post("/linked/shelfie/", {"secret": "key"}, follow=True).text
    link = Link.objects.get()
    assert "robin@shelfie" in seen and link.next_at is None and link.collection == shelf
    said = {"shelfie-add": "none", "shelfie-send": "on"}
    robin.post("/linked/shelfie/change/", said)
    link.refresh_from_db()
    assert (link.add, link.send, link.collection) == ("none", True, None) and link.next_at
    robin.post("/linked/shelfie/change/", {"unlink": 1})
    assert not Connection.objects.exists() and not Link.objects.exists()


def test_only_into_a_collection_of_your_own_that_fits(robin, link, people):
    other = Collection.objects.create(owner=people["sam"], name="Sam's", type=CollectionType.objects.get(slug="books"))
    films = Collection.objects.create(owner=people["robin"], name="Films", type=CollectionType.objects.get(slug="dvds"))
    for wrong in (other, films):
        robin.post("/linked/shelfie/change/", {"shelfie-add": "owned", "shelfie-collection": wrong.pk})
        link.refresh_from_db()
        assert link.collection_id not in (other.pk, films.pk)


def test_linking_with_a_code(robin, shelfie, monkeypatch):
    shelfie.signin = DeviceSignIn("id", "https://a.example", "https://b.example")
    pending = Pending("WXYZ-1", "https://shelfie.example/go", "secret-device-code")
    answers = [None, Tokens("access", "refresh", 99.0)]
    monkeypatch.setattr(accounts, "begin", lambda *args: pending)
    monkeypatch.setattr(accounts, "finish", lambda *args: answers.pop(0))
    seen = robin.post("/linked/shelfie/", follow=True).text
    assert "WXYZ-1" in seen and "secret-device-code" not in seen
    assert "hasn&#x27;t heard from you yet" in robin.post("/linked/finish/", follow=True).text
    robin.post("/linked/finish/")
    held = Connection.objects.get()
    assert (held.secret, held.state["refresh"]) == ("access", "refresh") and "WXYZ-1" not in robin.get("/linked/").text


def test_old_tokens_are_saved_before_they_are_used(shelfie, link, monkeypatch):
    shelfie.signin = DeviceSignIn("id", "https://a.example", "https://b.example")
    shelfie.fails = Busy("Too fast.", 300)
    link.connection.state = {"refresh": "old", "expires_at": 1.0}
    link.connection.save()
    monkeypatch.setattr(syncing, "renew", lambda *args: Tokens("fresh", "next", 9e12))
    syncing.sync_accounts()
    held = Connection.objects.get()
    assert (held.secret, held.state["refresh"]) == ("fresh", "next")
    link.refresh_from_db()
    assert link.problem == "" and link.next_at > timezone.now() + timedelta(minutes=4)


def test_both_ways(shelfie, link, book, people):
    shelfie.books = {"7": there("7", status=Status.READING, pages_read=50)}
    syncing.sync(link)
    mine = Personal.objects.get()
    assert (mine.item, mine.user, mine.status, mine.pages_read) == (book, people["robin"], "reading", 50)
    assert not shelfie.sent and link.synced_at and not link.problem

    mine.pages_read = 120
    mine.save()
    syncing.sync(link)
    assert [record.pages_read for record in shelfie.sent] == [120]
    syncing.sync(link)
    assert len(shelfie.sent) == 1

    shelfie.books["7"] = there("7", status=Status.READ, reads=[Read(finished=date(2026, 5, 1))], rating=Decimal("4.5"))
    syncing.sync(link)
    mine.refresh_from_db()
    assert (mine.status, mine.pages_read, mine.reads, mine.rating, mine.times) == (
        "read", None, [{"finished": "2026-05-01"}], Decimal("4.5"), 1,
    )  # fmt: skip
    assert len(shelfie.sent) == 1


def test_who_is_right():
    def side(**more):
        return {"status": "", "rating": "", "reads": [], "pages_read": None, "seconds_heard": None, **more}

    before = {"here": side(status="reading", pages_read=10), "there": side(status="reading", pages_read=10)}
    settle = syncing.settle
    assert (
        settle(before, side(status="reading", pages_read=20), side(status="reading", pages_read=30))["pages_read"] == 20
    )
    assert settle(before, side(status="reading", pages_read=10), side(status="read"))["status"] == "read"
    first = settle({}, side(status="read", rating="3"), side(status="reading"))
    assert (first["status"], first["rating"]) == ("reading", "3")
    # Half stars over there don't change what was said here.
    rated = {"here": side(rating="4.25"), "there": side(rating="4.25")}
    assert settle(rated, side(rating="4.25"), side(rating="4.5"))["rating"] == "4.25"


def test_only_what_is_owned_is_added(shelfie, link, shelf, people):
    shelfie.books = {
        "1": Record(title="Mine", source_id="1", owned=True),
        "2": Record(title="From the library", source_id="2", status=Status.READ),
        "3": Record(title="Some day", source_id="3", status=Status.WANTED),
    }
    syncing.sync(link)
    assert [item.title for item in shelf.items.all()] == ["Mine"] and Unfilled.objects.count() == 1
    # What someone takes away here doesn't come back.
    shelf.items.all().delete()
    syncing.sync(link)
    assert not shelf.items.exists()
    link.add = Link.Add.LISTS
    syncing.sync(link)
    assert [item.title for item in shelf.items.all()] == ["From the library"]


def test_what_is_only_here_goes_there_once(shelfie, link, book, people):
    syncing.sync(link)
    assert not shelfie.sent  # nobody said anything about it
    Personal.objects.create(item=book, user=people["robin"], status="read")
    Personal.objects.create(item=book, user=people["sam"], status="wanted")
    shelfie.unknown = True
    for _ in range(2):
        syncing.sync(link)
    assert [record.status for record in shelfie.sent] == [Status.READ]
    OutsideId.objects.all().delete()
    shelfie.unknown = False
    syncing.sync(link)
    assert OutsideId.objects.get().remote_id == "new-2"
    # Taken off the list there, it stays off.
    shelfie.books = {}
    syncing.sync(link)
    assert len(shelfie.sent) == 2


def test_nothing_is_sent_when_someone_says_so(shelfie, link, book, people):
    link.send = False
    Personal.objects.create(item=book, user=people["robin"], status="read", rating=4)
    shelfie.books = {"7": there("7", status=Status.READING)}
    syncing.sync(link)
    assert not shelfie.sent and Personal.objects.get().status == "reading"


def test_other_peoples_collections_are_left_alone(shelfie, link, people):
    theirs = Collection.objects.create(owner=people["sam"], name="Sam's", type=CollectionType.objects.get(slug="books"))
    Item.objects.create(collection=theirs, title="The Hobbit", identifier="9780261102217", added_by=people["sam"])
    shelfie.books = {"7": there("7", status=Status.READING)}
    syncing.sync(link)
    assert not Personal.objects.exists()


def test_an_account_that_can_not_get_in_waits_for_its_person(robin, shelfie, link):
    shelfie.fails = SignInNeeded("Shelfie no longer lets HoardStuff in. Link your account again.")
    syncing.sync_accounts()
    link.refresh_from_db()
    assert link.next_at is None
    assert "no longer lets HoardStuff in" in robin.get("/linked/").text
    shelfie.fails = None
    robin.post("/linked/shelfie/", {"secret": "new"})
    link.refresh_from_db()
    assert link.next_at and not link.problem
    shelfie.fails = RuntimeError("a fault in the plugin")
    syncing.sync_accounts()
    link.refresh_from_db()
    assert "Something went wrong" in link.problem and link.next_at > timezone.now()


def test_a_turn_that_takes_too_long_goes_on_later(shelfie, link, book, people, monkeypatch):
    Personal.objects.create(item=book, user=people["robin"], status="read")
    monkeypatch.setattr(syncing, "LONGEST", -1)
    syncing.sync(link)
    assert not shelfie.sent and link.synced_at is None and not link.problem
    assert link.next_at < timezone.now() + timedelta(minutes=2)
