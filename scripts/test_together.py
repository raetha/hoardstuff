"""Has several people do things at the very same moment, and checks that nothing is lost, doubled or broken by it.

    python scripts/test_together.py                       # everything, on SQLite
    python scripts/test_together.py places admins         # some of it
    HOARDSTUFF_DATABASE_URL=postgres://… python scripts/test_together.py

The tests with pytest have one connection to the database, so nothing there ever really happens at once. Here each
person has a thread and a connection of their own, as in the server. It uses a throwaway data folder, and a database
beside the given one that is made and dropped again. It never uses the network.

What goes wrong only now and then is tried ROUNDS times. A page may answer that someone else was quicker (409), or
that a thing is gone (404), but an error is never right."""

import argparse
import logging
import os
import random
import sys
import tempfile
import threading
import time
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROUNDS = 12
MIX = 15  # seconds that everyone does all sorts of things
SECRET = "a-long-secret"

sys.path.insert(0, str(ROOT))
os.environ["HOARDSTUFF_DATA_DIR"] = tempfile.mkdtemp(prefix="hoardstuff-together-")
os.environ["HOARDSTUFF_DEBUG"] = ""
os.environ["DJANGO_SETTINGS_MODULE"] = "tests.settings"

import django  # noqa: E402

django.setup()

import requests  # noqa: E402
from django.db import connection, connections  # noqa: E402
from django.db.models import F  # noqa: E402
from django.test import Client  # noqa: E402
from django.test.runner import DiscoverRunner  # noqa: E402
from django.urls import reverse  # noqa: E402

from hoardstuff import jobs  # noqa: E402
from hoardstuff.accounts.models import User  # noqa: E402
from hoardstuff.api import tokens as api_tokens  # noqa: E402
from hoardstuff.api.models import Token  # noqa: E402
from hoardstuff.bundles import keeping  # noqa: E402
from hoardstuff.groups.models import Group  # noqa: E402
from hoardstuff.inventory.models import Action, Collection, CollectionType, Item, Membership, Place  # noqa: E402
from hoardstuff.lending.models import BorrowRequest, Loan  # noqa: E402
from hoardstuff.lists.models import ThingList  # noqa: E402
from hoardstuff.tracking.models import Personal  # noqa: E402

TRIES = {}
wrong: Counter = Counter()
answers: Counter = Counter()


def trying(work):
    TRIES[work.__name__] = work
    return work


def check(fine, what: str) -> None:
    if not fine:
        wrong[what] += 1


class Forms(HTMLParser):
    """The forms of a page, each with what a browser would send."""

    def __init__(self):
        super().__init__()
        self.forms, self._name, self._first = [], "", False

    def handle_starttag(self, tag, attrs):
        about = dict(attrs)
        name, form = about.get("name"), self.forms[-1] if self.forms else {}
        if tag == "form":
            self.forms.append({})
        elif tag == "input" and name and about.get("type") not in ("file", "submit"):
            if about.get("type") not in ("checkbox", "radio") or "checked" in about:
                form[name] = about.get("value", "on" if "checked" in about else "")
        elif tag in ("select", "textarea") and name:
            form[name], self._name, self._first = "", name, True
        elif tag == "option" and self._name and (self._first or "selected" in about):
            form[self._name], self._first = about.get("value", ""), False

    def handle_data(self, data):
        if self.lasttag == "textarea" and self._name:
            self.forms[-1][self._name] = data.removeprefix("\n")

    def handle_endtag(self, tag):
        if tag in ("select", "textarea"):
            self._name = ""


class Person:
    """Someone with a browser."""

    def __init__(self, name: str, *, staff: bool = False):
        self.user = User.objects.create_user(name, f"{name}@example.org", SECRET, name=name.title(), is_staff=staff)
        self.browser = Client(raise_request_exception=False)
        self.browser.force_login(self.user)

    def confirmed(self):
        """For pages that ask for the password again."""
        self.browser.post(reverse("confirm"), {"password": SECRET})
        return self

    def does(self, page: str, *args, **sent):
        return lambda: self.post(page, *args, **sent)

    def post(self, page: str, *args, **sent):
        return self._answered(page, self.browser.post(reverse(page, args=args), sent))

    def get(self, page: str, *args):
        return self._answered(page, self.browser.get(reverse(page, args=args)))

    @staticmethod
    def _answered(page: str, answer):
        answers[answer.status_code] += 1
        if answer.status_code >= 500:
            kind, error = (answer.exc_info or (None, None))[:2]
            said = f"{kind.__name__}: {str(error).splitlines()[0][:150]}" if kind else ""
            wrong[f"{page} answered {answer.status_code}: {said}"] += 1
        return answer

    def filled_in(self, page: str, *args) -> dict:
        """What the form on a page would send if nobody touched it."""
        reader = Forms()
        reader.feed(self.get(page, *args).content.decode())
        return max(reader.forms, key=len, default={})

    def saves(self, page: str, *args, **changed):
        """Opens a form now, and sends it with these changes later."""
        return self.does(page, *args, **self.filled_in(page, *args) | changed)


def together(*work) -> list:
    """Does all of this at once, each in a thread of its own."""
    start, found = threading.Barrier(len(work)), [None] * len(work)

    def run(number, one):
        try:
            start.wait()
            found[number] = one()
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run, args=one) for one in enumerate(work)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return found


class Home:
    """A family of three who all manage it, with a collection that is everyone's. Alex and Sam run the server."""

    def __init__(self):
        self.alex, self.robin, self.sam = Person("alex", staff=True), Person("robin"), Person("sam", staff=True)
        self.everyone = (self.alex, self.robin, self.sam)
        self.family = Group.objects.create(name="Home", kind=Group.Kind.FAMILY)
        for one in self.everyone:
            self.family.people.create(user=one.user, manager=True)
        self.books = CollectionType.objects.get(slug="books")
        self.shelf, self.other = self.shelf_of(self.alex, "Ours"), self.shelf_of(self.alex, "More")

    def shelf_of(self, who: Person, name: str) -> Collection:
        shelf = Collection.objects.create(owner=who.user, name=name, type=self.books, joint=True)
        shelf.memberships.create(group=self.family, role=Membership.Role.MANAGER)
        return shelf

    def book(self, title: str = "Dune", **more) -> Item:
        return Item.objects.create(**{"collection": self.shelf, "title": title, "added_by": self.alex.user, **more})

    def place(self, name: str, parent=None) -> Place:
        return Place.objects.create(name=name, family=self.family, parent=parent)


def now(thing):
    return type(thing)._base_manager.filter(pk=thing.pk).first()


# ---- one thing


@trying
def editing(home):
    """Each changes another detail of a book that all of them have open."""
    book = home.book()
    together(
        home.alex.saves("item_edit", book.pk, maker="Frank Herbert"),
        home.robin.saves("item_edit", book.pk, year=1965),
        home.sam.saves("item_edit", book.pk, data_pages=412),
    )
    book = now(book)
    check(book.maker == "Frank Herbert" and book.year == 1965, "a detail someone saved was lost")
    check(book.data.get("pages") == 412, "a field someone saved was lost")


@trying
def counting(home):
    """Copies are counted while someone edits, and while the book is put away."""
    book, place = home.book(), home.place("Study")
    home.robin.get("item", book.pk)
    together(
        *(one.does("item_one_more", book.pk) for one in home.everyone * 2),
        home.alex.saves("item_edit", book.pk, maker="Frank Herbert"),
        home.robin.does("place_fill", place.pk, item=book.pk),
    )
    book = now(book)
    check(book.copies == 7, "copies were counted wrong")
    check(book.maker == "Frank Herbert" and book.place_id == place.pk, "an edit or a place was lost")


@trying
def boxes(home):
    """A book goes in a box while the box goes to another collection."""
    box, book = home.book("Box"), home.book()
    together(
        home.robin.does("item_contents", box.pk, item=book.pk),
        home.alex.does("item_move", box.pk, to=home.other.pk),
        home.sam.saves("item_edit", box.pk, maker="Someone"),
    )
    book, box = now(book), now(box)
    check(box.collection_id == home.other.pk and box.maker == "Someone", "a move or an edit was lost")
    check(book.box_id is None or book.collection_id == box.collection_id, "a thing isn't where its box is")


@trying
def putting_back(home):
    """Two books that were removed from a box come back, one with Undo and one from the bin, while the box moves and is
    counted."""
    box, one, two = home.book("Box"), home.book(), home.book("Emma")
    home.alex.post("item_contents", box.pk, item=[one.pk, two.pk])
    home.alex.post("item_remove", two.pk, why="bin")
    home.alex.post("item_remove", one.pk, why="bin")
    together(
        home.alex.does("undo", Action.objects.first().pk),
        home.sam.does("item_put_back", two.pk),
        home.robin.does("item_move", box.pk, to=home.other.pk),
        home.sam.does("item_one_more", box.pk),
    )
    box = now(box)
    for book in (now(one), now(two)):
        beside = book.binned_at or book.box_id is None
        check(beside or book.collection_id == box.collection_id, "a thing isn't where its box is")
        check(beside or book.copies == box.copies, "a thing isn't there as often as its box")


@trying
def deleting(home):
    """Someone deletes a book for good while others edit it or put it back."""
    book = home.book()
    edit = home.robin.saves("item_edit", book.pk, year=1965)
    home.alex.post("item_remove", book.pk, why="bin")
    gone = home.alex.does("item_delete", book.pk)
    said = together(gone, edit, home.sam.does("item_put_back", book.pk))
    deleted = said[0].status_code == 302
    check(not (deleted and now(book)), "something deleted for good came back")


@trying
def undoing(home):
    """Two undo the same change."""
    book = home.book()
    home.robin.saves("item_edit", book.pk, title="Emma")()
    action = Action.objects.first()
    together(home.alex.does("undo", action.pk), home.sam.does("undo", action.pk), home.robin.does("undo", action.pk))
    check(now(book).title == "Dune", "undoing at once put the change back")


@trying
def lending(home):
    """Two lend the only copy, and two answer the same request."""
    book, twice = home.book(), home.book("Emma", copies=2)
    together(home.alex.does("item_lend", book.pk, name="Kim", lent_on="2026-01-02"),
             home.sam.does("item_lend", book.pk, name="Lee", lent_on="2026-01-02"))  # fmt: skip
    check(Loan.objects.filter(item=book).count() == 1, "one copy was lent twice")
    guest = User.objects.create_user(f"guest{book.pk}", f"guest{book.pk}@example.org", SECRET, name="Guest")
    home.shelf.memberships.create(user=guest, role=Membership.Role.VIEWER)
    asked = BorrowRequest.objects.create(item=twice, user=guest)
    together(*(one.does("request_answer", asked.pk, yes=1) for one in home.everyone))
    check(Loan.objects.filter(item=twice).count() == 1, "one request became several loans")


@trying
def programs(home):
    """A program sends the same thing twice at once, and two change the same part of a book that they saw before."""
    for one in home.everyone:
        text = f"hoard_{one.user.username}{Token.objects.count()}"
        Token.objects.create(user=one.user, name="App", digest=api_tokens._digest(text), changes=True)
        one.program = {"Authorization": f"Bearer {text}"}

    def asks(who, method: str, address: str, sent: dict, **more):
        def ask():
            there = f"/api/v1/{address}"
            how = {"content_type": "application/json", "headers": who.program | more}
            return Person._answered(f"{method} {address}", getattr(Client(), method)(there, sent, **how))

        return ask

    add = asks(home.alex, "post", f"collections/{home.shelf.pk}/items", {"title": "Twice"}, **{"Idempotency-Key": "1"})
    said = [answer.json()["item"]["id"] for answer in together(add, add, add) if answer.status_code == 201]
    check(Item.objects.filter(title="Twice").count() == 1, "what was sent twice was made twice")
    check(len(set(said)) == 1, "the same key got different answers")
    book = home.book()
    found = together(
        *(
            asks(one, "patch", f"items/{book.pk}", {"maker": one.user.username, "was": {"maker": ""}})
            for one in home.everyone
        ),
        asks(home.alex, "patch", f"items/{book.pk}", {"year": 1965, "was": {"year": None}}),
    )
    check(sum(one.status_code == 200 for one in found[:3]) == 1, "one program overwrote what another just saved")
    check(now(book).year == 1965, "a part that only one program changed was lost")
    Item.objects.filter(title="Twice").delete()


# ---- what is one person's own


@trying
def clicking_twice(home):
    """The same person on two devices."""
    book, robin = home.book(), home.robin
    together(
        *[robin.does("item_lists", book.pk, favorite=1)] * 3, *[robin.does("personal", book.pk, status="read")] * 3
    )
    check(ThingList.objects.filter(owner=robin.user, favorites=True).count() == 1, "favorites were started twice")
    check(Personal.objects.filter(user=robin.user, item=book).count() == 1, "what someone noted wasn't kept once")


# ---- places


@trying
def places(home):
    """Each puts a place in another one, which would make a circle, and all name a new one the same."""
    attic, box = home.place("Attic"), home.place("Box")
    shelf, tin = home.place("Shelf", attic), home.place("Tin", box)
    together(
        home.alex.saves("place_edit", attic.pk, parent=tin.pk),
        home.robin.saves("place_edit", box.pk, parent=shelf.pk),
    )
    for one in (attic, box, shelf, tin):
        seen, at = set(), now(one)
        while at and at.pk not in seen:
            seen.add(at.pk)
            at = at.parent
        check(at is None, "places are inside each other in a circle")
    books = [home.book(), home.book("Emma"), home.book("Persuasion")]
    together(
        *(
            who.saves("item_edit", book.pk, place_new="Cellar > Rack")
            for who, book in zip(home.everyone, books, strict=True)
        )
    )
    check(Place.objects.filter(name="Cellar").count() == 1, "one place was made twice")
    Place.objects.all().delete()


@trying
def tidying(home):
    """A place is deleted while someone makes another inside it and puts things there."""
    attic, book = home.place("Attic"), home.book()
    said = together(
        home.alex.does("place_delete", attic.pk),
        home.robin.does("places", name="Trunk", note="", parent=attic.pk, holder=str(home.family.pk)),
        home.sam.saves("item_edit", book.pk, place=attic.pk),
    )
    made = said[1].status_code == 302
    check(not made or Place.objects.filter(name="Trunk").exists(), "a new place went with the one around it")
    Place.objects.all().delete()


@trying
def emptying(home):
    """A place is deleted while someone puts a book in a box there, and someone else puts one in the place."""
    room = home.place("Study")
    shelf = home.place("Shelf", room)
    box, book, loose = home.book("Box", place=shelf), home.book(), home.book("Emma")
    said = together(
        home.alex.does("place_delete", shelf.pk),
        home.robin.does("item_contents", box.pk, item=book.pk),
        home.sam.saves("item_edit", loose.pk, place=shelf.pk),
    )
    check(said[0].status_code == 302, "a place could not be deleted")
    check(now(box).place_id == room.pk, "a box lost its place")
    check(now(book).box_id is None or now(book).place_id == room.pk, "a thing in a box lost its place")
    check(said[2].status_code != 302 or now(loose).place_id == room.pk, "a thing lost the place it was just given")
    Place.objects.all().delete()


@trying
def undeleting(home):
    """A deleted place comes back while someone moves what was in it, and someone else names a new one the same."""
    room = home.place("Study")
    shelf = home.place("Shelf", room)
    book, other = home.book(place=shelf), home.book("Emma", place=shelf)
    attic = home.place("Attic")
    home.alex.does("place_delete", shelf.pk)()
    action = Action.objects.filter(by=home.alex.user).first()
    said = together(
        home.alex.does("undo", action.pk),
        home.robin.does("places", name="Shelf", note="", parent=room.pk, holder=str(home.family.pk)),
        home.sam.saves("item_edit", book.pk, place=attic.pk),
    )
    check(said[0].status_code == 302, "a place could not come back")
    check(Place.objects.filter(name="Shelf").count() == 1, "two places there have the same name")
    came_back = Place.objects.filter(pk=shelf.pk).exists()
    check(now(other).place_id == (shelf.pk if came_back else room.pk), "a thing isn't where its place is")
    check(said[2].status_code != 302 or now(book).place_id == attic.pk, "a thing didn't stay where it was just put")
    Place.objects.all().delete()


# ---- people


@trying
def managers(home):
    """The two who manage a group both stop."""
    group = Group.objects.create(name="Club", kind=Group.Kind.FRIENDS)
    one, two = (group.people.create(user=who.user, manager=True) for who in (home.alex, home.sam))
    group.people.create(user=home.robin.user)
    together(home.alex.does("group_leave", group.pk), home.sam.does("group_person", group.pk, member=two.pk))
    check(group.people.filter(manager=True).exists(), "a group has nobody who manages it")
    group.people.filter(pk=one.pk).update(manager=True)
    kim = User.objects.create_user(f"kim{group.pk}", f"kim{group.pk}@example.org", SECRET, name="Kim")
    boss = home.alex if group.people.filter(user=home.alex.user, manager=True).exists() else home.sam
    together(*[boss.does("group_person", group.pk, user=kim.pk)] * 3)
    check(group.people.filter(user=kim).count() == 1, "someone isn't in a group once")
    group.delete()


@trying
def admins(home):
    """The two who run the server each take that from the other."""
    alex, sam = home.alex.confirmed(), home.sam.confirmed()
    together(alex.does("person_action", sam.user.pk, action="member"),
             sam.does("person_action", alex.user.pk, action="member"))  # fmt: skip
    check(User.objects.filter(is_staff=True, is_active=True).exists(), "nobody runs the server any more")
    User.objects.filter(pk__in=[alex.user.pk, sam.user.pk]).update(is_staff=True, is_active=True)


@trying
def sharing(home):
    """A collection is shared with the same person from two devices."""
    guest = User.objects.create_user("guest-of-all", "guest-of-all@example.org", SECRET, name="Guest")
    together(*[home.alex.does("collection_sharing", home.shelf.pk, who=f"u{guest.pk}", role="viewer")] * 3)
    check(home.shelf.memberships.filter(user=guest).count() == 1, "a collection isn't shared once")
    guest.delete()


@trying
def leaving(home):
    """Someone deletes their account, or a collection for good, while others add to it."""
    kim = Person(f"kim{time.monotonic_ns()}").confirmed()
    home.family.people.create(user=kim.user)
    shelf, old = home.shelf_of(kim, "Kim's"), home.shelf_of(home.alex, "Old")
    shelf.joint = False
    shelf.save()
    book = home.book("Hers", collection=shelf, owner=kim.user)
    asked = {name: "delete" for name in kim.filled_in("account_delete") if name.startswith("things-")}
    said = together(
        kim.does("account_delete", confirm=kim.user.username, **asked),
        *(who.does("item_new", shelf.pk, save=1, title=f"By {who.user}", copies=1) for who in home.everyone),
    )
    kept = sum(one.status_code == 302 and "/items/" in one.url for one in said[1:])
    check(Item.objects.filter(title__startswith="By ").count() == kept, "what others added went with an account")
    check(not (said[0].status_code == 302 and now(book)), "something of a deleted account is still there")
    home.alex.post("collection_delete", old.pk, confirm=old.name)
    together(home.alex.does("collection_erase", old.pk), home.alex.does("collection_put_back", old.pk))
    Item.objects.filter(title__startswith="By ").delete()


# ---- everything


@trying
def everything(home):
    """Everyone does all sorts of things with the same few things for a while."""
    books = [home.book(f"Book {n}", copies=2) for n in range(6)]
    spots = [home.place(f"Place {n}") for n in range(4)]
    shelves = [home.shelf, home.other]
    until = time.monotonic() + MIX
    done = Counter()

    def turn(who: Person, pick: random.Random) -> str:
        """One thing that someone does. What was removed or counted with another makes room for a new one."""
        n, m = pick.sample(range(len(books)), 2)
        if not Item.objects.filter(pk=books[n].pk).exists() and pick.random() < 0.5:
            books[n] = home.book(f"Book {n}", copies=2)
        one, two = books[n], books[m]
        spot, inside = pick.sample(spots, 2)
        name, work = pick.choice([
            ("edit", lambda: who.saves("item_edit", one.pk, year=pick.randrange(1900, 2000))()),
            ("one more", who.does("item_one_more", one.pk)),
            ("apart", who.does("item_apart", one.pk)),
            ("together", who.does("item_join", one.pk, other=two.pk)),
            ("in a box", who.does("item_contents", one.pk, item=two.pk)),
            ("out", who.does("item_out", one.pk)),
            ("move", who.does("item_move", one.pk, to=pick.choice(shelves).pk)),
            ("remove", who.does("item_remove", one.pk, why="bin", count=1)),
            ("back", who.does("item_put_back", one.pk)),
            ("fill", who.does("place_fill", spot.pk, item=[one.pk, two.pk])),
            ("place", lambda: who.saves("place_edit", spot.pk, parent=inside.pk)()),
            ("several", who.does("several_change", items=f"{one.pk},{two.pk}", do="move", to=shelves[0].pk)),
            ("yours", who.does("personal", one.pk, status="read")),
            ("list", who.does("item_lists", one.pk, name="Best")),
            ("lend", who.does("item_lend", one.pk, name="Kim", lent_on="2026-01-02")),
            ("shelf", lambda: who.get("collection", pick.choice(shelves).pk)),
            ("look", lambda: who.get("item", one.pk)),
            ("home", lambda: who.get("home")),
            ("search", lambda: who.get("search")),
            ("changes", lambda: who.get("changes")),
            ("undo", lambda: (last := Action.objects.first()) and who.post("undo", last.pk)),
        ])  # fmt: skip
        work()
        return name

    def busy(who: Person, seed: int):
        pick = random.Random(seed)

        def go():
            while time.monotonic() < until:
                done[turn(who, pick)] += 1

        return go

    together(*(busy(who, seed) for seed, who in enumerate(home.everyone * 4)))
    print(f"    {done.total()} pages in {MIX} seconds")
    # What is in the bin only finds its box again when it is put back.
    inside = Item.objects.filter(box__isnull=False)
    astray = inside.exclude(collection=F("box__collection"), copies=F("box__copies"))
    check(not astray.exists(), "a thing isn't where its box is")
    check(not inside.exclude(box__box=None).exists(), "a box is in a box")
    for item in Item.objects.all():
        check(item.copies >= 1, "a thing has no copies")
        check(sum(row.count for row in keeping.rows_of([item]).get(item.pk, [])) <= item.copies, "too many in decks")
    Item.everything.all().delete()
    Place.objects.all().delete()


def refuse(*args, **kwargs):
    raise requests.ConnectionError("this never uses the network")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tries", nargs="*", help=", ".join(TRIES))
    parser.add_argument("--rounds", type=int, default=ROUNDS)
    asked = parser.parse_args()
    if unknown := set(asked.tries) - set(TRIES):
        parser.error(f"there is no {', '.join(sorted(unknown))}")
    requests.Session.request = refuse
    jobs.soon = lambda work, *given: None  # it would go on after the database is gone
    logging.disable()  # what matters is in the answers
    sys.setswitchinterval(1e-4)  # threads take turns more often, so that more can go wrong

    if connection.vendor == "sqlite":  # in a file, since threads would share the one connection of one in memory
        connection.settings_dict["TEST"]["NAME"] = os.path.join(os.environ["HOARDSTUFF_DATA_DIR"], "together.db")
    runner = DiscoverRunner(verbosity=0, interactive=False)
    made = runner.setup_databases()
    failed = False
    try:
        home = Home()
        for name in asked.tries or TRIES:
            wrong.clear()
            answers.clear()
            begun = time.monotonic()
            for _ in range(1 if name == "everything" else asked.rounds):
                try:
                    TRIES[name](home)
                except Exception as error:
                    wrong[f"it could not go on: {type(error).__name__}: {error}"] += 1
            took = time.monotonic() - begun
            codes = ", ".join(f"{count} × {code}" for code, count in sorted(answers.items()))
            print(f"{'WRONG' if wrong else 'fine '} {name}  {took:.1f} s  {codes}", flush=True)
            for what, times in wrong.most_common():
                print(f"    {times} × {what}", flush=True)
            failed |= bool(wrong)
    finally:
        runner.teardown_databases(made)
    sys.exit(failed)


if __name__ == "__main__":
    main()
