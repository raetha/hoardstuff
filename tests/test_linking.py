"""Linked accounts: signing in, and keeping both sides in step."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from hoardstuff.connections.models import Connection
from hoardstuff.importing.models import Unfilled
from hoardstuff.inventory.models import Collection, CollectionType, Item, PersonalType
from hoardstuff.plugins import Busy, DeviceSignIn, Plugin, Read, Record, ServiceError, SignInNeeded, Status
from hoardstuff.plugins.loading import loaded
from hoardstuff.plugins.signin import Pending, Tokens
from hoardstuff.tracking import accounts, syncing
from hoardstuff.tracking.models import Link, OutsideId, Personal, Synced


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
def link(shelfie, people, shelf):
    held = Connection.objects.create(service="shelfie", user=people["robin"], secret="key")
    link = Link.objects.create(connection=held, next_at=timezone.now())
    link.synced.create(collection=shelf, add="owned")
    return link


def there(number, **more):
    return Record(title="The Hobbit", identifier="9780261102217", source_id=number, **more)


def test_linking_with_a_key(robin, shelfie, shelf):
    page = f"/collections/{shelf.pk}/sync/"
    assert "Shelfie" in robin.get("/linked/").text and "Shelfie" in robin.get(page).text
    wrong = robin.post("/linked/shelfie/", {"secret": "wrong", "for": shelf.pk}, follow=True)
    assert "That key doesn&#x27;t work." in wrong.text and wrong.redirect_chain[-1][0] == page
    assert not Connection.objects.exists()
    seen = robin.post("/linked/shelfie/", {"secret": "key", "for": shelf.pk}, follow=True).text
    link = Link.objects.get()
    assert "robin@shelfie" in seen and ">Start</button>" in seen and link.next_at is None and not link.synced.exists()
    robin.post(f"{page}shelfie/", {"shelfie-add": "none", "shelfie-way": "both"})
    link.refresh_from_db()
    synced = link.synced.get()
    assert (synced.collection, synced.add, synced.send) == (shelf, "none", True) and link.next_at
    robin.post(f"{page}shelfie/", {"stop": 1})
    link.refresh_from_db()
    assert not link.synced.exists() and link.next_at is None and Connection.objects.exists()
    robin.post("/linked/shelfie/unlink/")
    assert not Connection.objects.exists() and not Link.objects.exists()


def test_comparing_is_offered_where_there_is_a_choice(robin, people):
    for slug, offered in (("dvds", True), ("music", False)):  # Trakt and Simkl, and only Discogs
        kind = CollectionType.objects.get(slug=slug)
        shelf = Collection.objects.create(owner=people["robin"], name=slug, type=kind)
        assert ("guide/comparing.html" in robin.get(f"/collections/{shelf.pk}/sync/").text) == offered


def test_nothing_starts_before_someone_chose_how(robin, shelfie, shelf, monkeypatch):
    page = f"/collections/{shelf.pk}/sync/"
    before = robin.get(page).text
    assert "Every hour, both ways" in before and "Changes there" in before and 'name="shelfie-way"' not in before
    monkeypatch.setattr(Shelfie, "push", Plugin.push)
    monkeypatch.setattr(shelfie, "knows_owned", False, raising=False)
    robin.post("/linked/shelfie/", {"secret": "key", "for": shelf.pk})
    assert Link.objects.get().next_at is None and not Synced.objects.exists()
    seen = robin.get(page).text
    assert 'value="both"' not in seen and "Every hour, from there to here" in seen
    robin.post(f"{page}shelfie/", {"shelfie-way": "both"})  # which it can't
    assert not Synced.objects.exists()
    robin.post(f"{page}shelfie/", {"shelfie-way": "in"})
    assert Synced.objects.get().collection == shelf and Link.objects.get().next_at


def test_bringing_in_once(robin, shelfie, link, shelf, book, people):
    """Nothing goes there, and afterwards the collection is like any that syncs with nothing."""
    Personal.objects.create(item=book, user=people["robin"], status="read")
    shelfie.books = {"8": Record(title="Dune", source_id="8", owned=True)}
    page = f"/collections/{shelf.pk}/sync/"
    said = robin.post(f"{page}shelfie/", {"shelfie-add": "owned", "shelfie-way": "once"}, follow=True).text
    assert "After that, nothing syncs." in said
    shelfie.fails = ServiceError("Shelfie is away.")
    syncing.sync(link := Link.objects.get())
    assert link.synced.get().done_at is None and link.next_at  # it tries again
    shelfie.fails = None
    syncing.sync(link)
    link.refresh_from_db()
    assert {item.title for item in shelf.items.all()} == {"The Hobbit", "Dune"} and not shelfie.sent
    assert link.synced.get().done_at and link.next_at is None and link.synced_at
    seen = robin.get(page).text
    assert "Nothing syncs now." in seen and ">Start</button>" in seen and "Sync now" not in seen
    assert "Synced with Shelfie" not in robin.get(f"/collections/{shelf.pk}/").text
    # Another time brings in what is new, and not what someone removed here since.
    Item.objects.filter(title="Dune").delete()
    shelfie.books["9"] = Record(title="Emma", source_id="9", owned=True)
    robin.post(f"{page}shelfie/", {"shelfie-add": "owned", "shelfie-way": "once"})
    syncing.sync(Link.objects.get())
    assert {item.title for item in shelf.items.all()} == {"The Hobbit", "Emma"}


def test_once_for_one_collection_and_always_for_another(shelfie, link, shelf, people):
    link.synced.update(once=True)
    other = Collection.objects.create(owner=people["robin"], name="Attic", type=shelf.type)
    link.synced.create(collection=other, send=False)
    syncing.sync(link)
    link.refresh_from_db()
    assert [synced.collection for synced in link.active] == [other] and link.next_at


def test_only_a_collection_of_your_own_that_fits(robin, link, people):
    other = Collection.objects.create(owner=people["sam"], name="Sam's", type=CollectionType.objects.get(slug="books"))
    seen = Collection.objects.create(owner=people["sam"], name="Seen", type=other.type)
    seen.memberships.create(user=people["robin"], role="viewer")
    films = Collection.objects.create(owner=people["robin"], name="Films", type=CollectionType.objects.get(slug="dvds"))
    for wrong, answer in ((other, 404), (seen, 403), (films, 404)):
        said = {"shelfie-add": "owned"}
        assert robin.post(f"/collections/{wrong.pk}/sync/shelfie/", said).status_code == answer
        assert robin.post("/linked/shelfie/", {"secret": "key", "for": wrong.pk}).status_code == answer
    assert Synced.objects.count() == 1


def test_only_the_collections_someone_chose(robin, shelfie, link, shelf, book, people):
    other = Collection.objects.create(owner=people["robin"], name="Attic", type=shelf.type)
    dune = Item.objects.create(collection=other, title="Dune", added_by=people["robin"])
    Personal.objects.create(item=dune, user=people["robin"], status="read")
    shelfie.books = {"7": there("7", status=Status.READ), "8": Record(title="Dune", source_id="8", owned=True)}
    syncing.sync(link)
    # Dune isn't sent, isn't changed, and isn't added a second time.
    assert not shelfie.sent and [item.title for item in shelf.items.all()] == ["The Hobbit"]
    assert not OutsideId.objects.filter(item=dune).exists()
    page = f"/collections/{other.pk}/sync/"
    assert "Now added to Robin&#x27;s books" in robin.get(page).text
    robin.post(f"{page}shelfie/", {"shelfie-add": "owned", "shelfie-way": "both"})
    assert {synced.collection: synced.add for synced in link.synced.all()} == {shelf: "none", other: "owned"}
    shelfie.books["9"] = Record(title="Emma", source_id="9", owned=True)
    syncing.sync(Link.objects.get())
    assert {item.title for item in other.items.all()} == {"Dune", "Emma"}
    assert OutsideId.objects.get(item=dune).remote_id == "8"


def test_a_service_is_asked_nothing_without_a_collection(shelfie, link):
    link.synced.all().delete()
    shelfie.fails = AssertionError("asked")
    syncing.sync_accounts()
    link.refresh_from_db()
    assert link.next_at is None and link.synced_at is None and not link.problem


def test_a_collection_added_during_a_sync_gets_its_own(shelfie, link, monkeypatch):
    def pull(account):
        Link.objects.update(next_at=timezone.now())
        return []

    monkeypatch.setattr(shelfie, "pull", pull)
    syncing.sync(link)
    link.refresh_from_db()
    assert link.next_at <= timezone.now()


def test_the_sign_is_only_for_who_linked_it(robin, client, link, shelf, people):
    shelf.memberships.create(user=people["sam"], role="member")
    shelf.public_token = "t" * 43
    shelf.save()
    page = f"/collections/{shelf.pk}/"
    for address in ("/", page):
        assert "Synced with Shelfie" in robin.get(address).text
    assert "Synced with" not in robin.get(f"/shared/{shelf.public_token}/").text
    Link.objects.update(problem="No.", next_at=None)
    assert "Shelfie needs you to sign in again" in robin.get(page).text
    client.force_login(people["sam"])
    for address in ("/", page, f"{page}sync/"):
        seen = client.get(address).text
        assert "Synced with" not in seen and "sign in again" not in seen and "robin@" not in seen


def test_linking_with_a_code(robin, shelfie, shelf, monkeypatch):
    shelfie.signin = DeviceSignIn("id", "https://a.example", "https://b.example")
    pending = Pending("WXYZ-1", "https://shelfie.example/go", "secret-device-code")
    answers = [None, None, Tokens("access", "refresh", 99.0)]
    monkeypatch.setattr(accounts, "begin", lambda *args: pending)
    monkeypatch.setattr(accounts, "finish", lambda *args: answers.pop(0))
    seen = robin.post("/linked/shelfie/", {"for": shelf.pk}, follow=True).text
    assert "WXYZ-1" in seen and "secret-device-code" not in seen
    assert "hasn&#x27;t heard from you yet" in robin.post("/linked/finish/", follow=True).text
    # The page looks by itself when someone comes back to it, and then says nothing when it is too early.
    seen = robin.post("/linked/finish/", {"looked": 1}, follow=True).text
    assert "WXYZ-1" in seen and "heard from you" not in seen and 'data-looks="5"' in seen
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
    link.synced.update(add=Synced.Add.LISTS)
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
    link.synced.update(send=False)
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


def test_unlinking_during_a_sync(shelfie, link, monkeypatch):
    def pull(account):
        Connection.objects.all().delete()
        return []

    monkeypatch.setattr(shelfie, "pull", pull)
    syncing.sync(link)
    assert not Connection.objects.exists() and not Link.objects.exists()


def test_linking_again_during_a_sync(shelfie, link, monkeypatch):
    def pull(account):
        Connection.objects.update(secret="new", state={"refresh": "new"})
        raise SignInNeeded("That key doesn't work.")

    monkeypatch.setattr(shelfie, "pull", pull)
    syncing.sync(link)
    link.refresh_from_db()
    assert (link.connection.secret, link.connection.state) == ("new", {"refresh": "new"})
    assert link.problem == "" and link.next_at


def test_a_plugin_gets_only_what_its_person_may_know(shelfie, link, shelf, book, people):
    shelf.memberships.create(user=people["sam"], role="member")
    fields = [{"key": "my-worth", "label": "Insured for", "kind": "text", "private": True}]
    PersonalType.objects.create(user=people["robin"], type=shelf.type, fields=fields)
    book = Item.objects.get(pk=book.pk)
    book.data["my-worth"] = "Fortune"
    book.acquired_on = date(2024, 5, 1)
    book.save()
    Connection.objects.update(user=people["sam"])
    Personal.objects.create(item=book, user=people["sam"], status="read")
    syncing.sync(Link.objects.get())
    sent = shelfie.sent[0]
    assert (sent.data, sent.acquired_on, sent.owned) == ({"format": "Hardcover", "pages": 310}, None, False)
    assert sent.status == Status.READ


def test_a_long_number_is_recognised_again(shelfie, link, people):
    number = "9" * 100
    shelfie.books = {number: Record(title="Dune", source_id=number, owned=True)}
    syncing.sync(link)
    Item.objects.filter(title="Dune").update(title="Another name for it")
    shelfie.books = {number: Record(title="Dune", source_id=number, owned=True, status=Status.READ)}
    syncing.sync(link)
    assert Personal.objects.get().status == "read" and OutsideId.objects.get().remote_id == number[:80]


def test_signing_in_again_keeps_everything(robin, shelfie, link, shelf, book, monkeypatch):
    shelfie.signin = DeviceSignIn("id", "https://a.example", "https://b.example")
    shelfie.books = {"7": there("7", status=Status.READING), "8": Record(title="Dune", source_id="8", owned=True)}
    link.synced.update(send=False)
    syncing.sync(link)
    shelf.items.filter(title="Dune").delete()
    shelfie.fails = SignInNeeded("Shelfie no longer lets HoardStuff in. Link your account again.")
    syncing.sync(link)
    link.refresh_from_db()
    before = (link.pk, link.added, list(link.synced.values()), list(OutsideId.objects.values()))
    assert link.stopped and link.added == ["8"]

    page = f"/collections/{shelf.pk}/sync/"
    assert "Link Shelfie again" in robin.get(page).text
    monkeypatch.setattr(accounts, "begin", lambda *args: Pending("WXYZ-1", "https://shelfie.example/go", "device"))
    monkeypatch.setattr(accounts, "finish", lambda *args: Tokens("fresh", "next", 9e12))
    robin.post("/linked/shelfie/", {"for": shelf.pk})
    assert robin.post("/linked/finish/").url == page
    link = Link.objects.get()
    assert (link.pk, link.added, list(link.synced.values()), list(OutsideId.objects.values())) == before
    assert not link.stopped and link.next_at and link.connection.secret == "fresh"
    shelfie.fails = None
    syncing.sync(link)
    assert not link.problem and [item.title for item in shelf.items.all()] == ["The Hobbit"]


def test_a_code_that_worked_is_never_lost(robin, shelfie, shelf, monkeypatch, caplog):
    """It works only once, so the account stays linked when the service then can't say whose it is."""
    shelfie.signin = DeviceSignIn("id", "https://a.example", "https://b.example")
    monkeypatch.setattr(accounts, "begin", lambda *args: Pending("WXYZ-1", "https://shelfie.example/go", "device"))
    monkeypatch.setattr(accounts, "finish", lambda *args: Tokens("access", "refresh", 9e12))
    working = shelfie.check
    for fault in (ServiceError("Shelfie answered with an error (405)."), KeyError("user")):
        monkeypatch.setattr(shelfie, "check", lambda account, fault=fault: (_ for _ in ()).throw(fault))
        robin.post("/linked/shelfie/", {"for": shelf.pk})
        assert "Shelfie is linked." in robin.post("/linked/finish/", follow=True).text
        link = Link.objects.get()
        assert link.connection.secret == "access" and link.name == "" and not link.problem
        assert "Shelfie doesn't say whose account was linked" in caplog.text
        assert "Unlink Shelfie" in robin.get("/linked/").text
    robin.post(f"/collections/{shelf.pk}/sync/shelfie/", {"shelfie-add": "none", "shelfie-way": "in"})
    monkeypatch.setattr(shelfie, "check", working)
    syncing.sync_accounts()
    link.refresh_from_db()
    assert link.name == "robin@shelfie" and link.synced_at
    assert "Shelfie synced for 'robin': 0 on the list there" in caplog.text


def test_an_account_the_service_refuses_shows_that(robin, shelfie, shelf, monkeypatch):
    shelfie.signin = DeviceSignIn("id", "https://a.example", "https://b.example")
    monkeypatch.setattr(accounts, "begin", lambda *args: Pending("WXYZ-1", "https://shelfie.example/go", "device"))
    monkeypatch.setattr(accounts, "finish", lambda *args: Tokens("wrong", "refresh", 9e12))
    robin.post("/linked/shelfie/", {"for": shelf.pk})
    robin.post("/linked/finish/")
    assert Link.objects.get().stopped
    for page in ("/linked/", f"/collections/{shelf.pk}/sync/"):
        seen = robin.get(page).text
        assert "That key doesn&#x27;t work." in seen and "Link Shelfie again" in seen


def test_what_goes_wrong_is_in_the_log(shelfie, link, caplog):
    shelfie.fails = ServiceError("Shelfie answered with an error (500).")
    syncing.sync(link)
    assert "shelfie could not be synced for 'robin': Shelfie answered with an error (500)." in caplog.text
