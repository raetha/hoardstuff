"""Adding answers at once. The cover and the last details follow."""

import threading

import pytest
import requests
from django.urls import reverse
from django.utils import timezone

from hoardstuff import jobs, lookup
from hoardstuff.importing import filling
from hoardstuff.importing.models import Unfilled
from hoardstuff.inventory import covers
from hoardstuff.inventory.models import Collection, CollectionType
from hoardstuff.lookup import http
from tests.conftest import Answer

DUNE = lookup.Candidate(
    "Dune", "openlibrary", "OL1M", maker="Frank Herbert", identifier="9780441013593",
    cover_url="https://covers.example/dune.jpg",
)  # fmt: skip
BOOK = {"openlibrary.org/books/OL1M": {"edition_name": "First"}}


@pytest.fixture
def later(monkeypatch):
    """What would be done after the page has answered."""
    asked = []
    monkeypatch.setattr(jobs, "soon", lambda work, *given: asked.append((work, given)))
    return lambda: [work(*given) for work, given in asked]


@pytest.fixture
def add(client, people, shelf):
    client.force_login(people["robin"])

    def one(found=DUNE):
        client.post(reverse("item_quick_add", args=[shelf.pk]), {"candidate": found.signed})
        return shelf.items.get()

    return one


def test_adding_asks_nobody_anything_first(client, add, later, web, picture):
    web.answers |= {"covers.example": picture(), **BOOK}
    dune = add()
    assert (dune.title, dune.maker, dune.cover, web.asked) == ("Dune", "Frank Herbert", "", [])
    page, waiting = reverse("item", args=[dune.pk]), reverse("item_waiting", args=[dune.pk])
    assert "on their way" in client.get(page).text and client.get(waiting).status_code == 204
    later()
    dune.refresh_from_db()
    assert dune.cover and dune.data["edition"] == "First" and not Unfilled.objects.exists()
    assert [list(change.values) for change in dune.changes.all()] == [["made"]]  # it is still part of adding it
    assert dune.cover_href in client.get(waiting).text and "data-waits" not in client.get(page).text


def test_what_was_changed_meanwhile_stays(client, people, add, later, web, picture):
    web.answers |= {"covers.example": picture(), **BOOK}
    dune = add()
    form = client.get(reverse("item_edit", args=[dune.pk])).context["form"]
    sent = {name: form[name].value() or "" for name in form.fields} | {"title": "Dune, my copy", "d_pages": "500"}
    sent = {name: value for name, value in sent.items() if name != "cover_file"}
    client.post(reverse("item_edit", args=[dune.pk]), sent)
    dune.refresh_from_db()
    assert dune.title == "Dune, my copy"
    later()
    dune.refresh_from_db()
    assert dune.title == "Dune, my copy" and dune.cover


def test_a_cover_that_fails_shows_and_can_be_fetched_again(client, add, web, picture):
    web.answers |= {"covers.example": Answer(b"", 503), **BOOK}
    dune = add()
    waiting, page = Unfilled.objects.get(), reverse("item", args=[dune.pk])
    assert dune.data["edition"] == "First" and waiting.tries == 1  # what did come is kept
    assert "tries again by itself" in client.get(page).text
    again = reverse("item_waiting", args=[dune.pk])
    assert "covers.example could not be reached." in client.post(again, follow=True).text
    web.answers["covers.example"] = picture()
    assert "Its cover and details are here." in client.post(again, follow=True).text
    dune.refresh_from_db()
    assert dune.cover and not Unfilled.objects.exists()


def test_details_that_fail_do_not_hold_up_the_cover(client, add, web, picture):
    web.answers |= {"covers.example": picture(), "openlibrary.org/books/OL1M": Answer(b"", 500)}
    dune = add()
    assert dune.cover and Unfilled.objects.get().tries == 1
    web.answers |= BOOK
    web.asked.clear()
    Unfilled.objects.update(not_before=timezone.now())
    filling.fill_in()
    dune.refresh_from_db()
    assert dune.data["edition"] == "First" and not Unfilled.objects.exists()
    assert not [url for url, _headers in web.asked if "covers.example" in url]  # that one was here


def test_no_cover_at_all_is_no_failure(add, web):
    web.answers |= BOOK
    assert not add().cover and not Unfilled.objects.exists()


def test_leaving_it_stops_the_trying(client, people, add, web):
    web.answers |= {"covers.example": Answer(b"", 503), **BOOK}
    dune = add()
    again = reverse("item_waiting", args=[dune.pk])
    client.force_login(people["sam"])
    assert client.get(again).status_code == client.post(again).status_code == 404
    client.force_login(people["robin"])
    client.post(again, {"leave": "1"})
    assert not Unfilled.objects.exists()


def test_a_restart_does_not_lose_it(add, later, web, picture):
    web.answers |= {"covers.example": picture(), **BOOK}
    dune = add()
    filling.fill_in()  # too early: it is being done
    assert Unfilled.objects.exists()
    Unfilled.objects.update(not_before=timezone.now())
    filling.fill_in()
    dune.refresh_from_db()
    assert dune.cover and not Unfilled.objects.exists()


def test_a_thing_removed_meanwhile_gets_no_files(shelf, people, add, later, web, picture, monkeypatch, settings):
    web.answers |= {"covers.example": picture(), **BOOK}
    dune, fetch = add(), covers.fetch

    def gone(*args, **more):
        type(dune).everything.filter(pk=dune.pk).delete()
        return fetch(*args, **more)

    monkeypatch.setattr(covers, "fetch", gone)
    before = {path for path in settings.MEDIA_ROOT.rglob("*.jpg")}
    later()
    assert {path for path in settings.MEDIA_ROOT.rglob("*.jpg")} == before


def test_only_a_name_that_cannot_be_found_now_is_tried_again(monkeypatch):
    def look(number):
        def fail(*args, **more):
            raise http.socket.gaierror(number, "no")

        return fail

    monkeypatch.setattr(http.socket, "getaddrinfo", look(http.socket.EAI_AGAIN))
    with pytest.raises(covers.NotNow):
        covers.fetch(["https://covers.example/1.jpg"], sure=True)
    monkeypatch.setattr(http.socket, "getaddrinfo", look(http.socket.EAI_NONAME))
    assert covers.fetch(["https://covers.example/1.jpg"], sure=True) is None


def test_soon_goes_on_after_a_mistake(monkeypatch):
    monkeypatch.undo()  # the real one
    monkeypatch.setattr(jobs.transaction, "on_commit", lambda work: work())
    for name in ("django.db.close_old_connections", "hoardstuff.clock.set_for"):
        monkeypatch.setattr(name, lambda *_: None)  # which would ask the database
    done, names = threading.Event(), []

    def wrong():
        names.append(threading.current_thread().name)
        raise requests.ConnectionError

    jobs.soon(wrong)
    jobs.soon(done.set)
    assert done.wait(5) and names == ["soon"]


def test_what_nobody_knows_may_be_for_another_collection(client, people, shelf, web):
    """Such as a book scanned into the films."""
    client.force_login(people["robin"])
    films, _more, _friend = (
        Collection.objects.create(owner=people[who], name=name, type=CollectionType.objects.get(slug=slug))
        for who, name, slug in (("robin", "Films", "dvds"), ("robin", "More films", "dvds"), ("sam", "Songs", "music"))
    )
    page = client.get(reverse("item_find", args=[films.pk]), {"q": "9780441013593"})
    assert f'href="{reverse("scan_add")}?q=9780441013593"' in page.text and "Is it something else?" in page.text
    # A name says nothing about what it is.
    assert "something else" not in client.get(reverse("item_find", args=[films.pk]), {"q": "Dune"}).text
    # More films know no more.
    shelf.delete()
    assert "something else" not in client.get(reverse("item_find", args=[films.pk]), {"q": "9780441013593"}).text
