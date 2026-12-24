"""The first page, and arranging it."""

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from hoardstuff.inventory.models import Collection, CollectionType, Item, PersonalType
from hoardstuff.lending.models import Loan
from hoardstuff.tracking.models import Personal

ARRANGE = "/arrange/"


@pytest.fixture
def films(people):
    kind = CollectionType.objects.get(slug="dvds")
    return Collection.objects.create(owner=people["robin"], name="A few films", type=kind)


@pytest.fixture
def robin(client, people):
    client.force_login(people["robin"])
    return client


def key(shelf):
    return f"shelf-{shelf.pk}"


def shown(client):
    return [part.key for part in client.get("/").context["parts"]]


def in_list(answer):
    return [part.key for part in answer.context["parts"]]


def old(*items):
    Item.objects.filter(pk__in=[item.pk for item in items]).update(added_at=timezone.now() - timedelta(days=31))


def test_shelves_start_by_name_and_empty_sections_dont_show(robin, shelf, films, book):
    assert shown(robin) == ["lately", key(films), key(shelf)]
    old(book)
    assert shown(robin) == [key(films), key(shelf)]
    assert in_list(robin.get(ARRANGE)) == ["going", "lately", key(films), key(shelf), "loans"]


def test_someone_arranges_their_page_and_nobody_elses(robin, client, people, shelf, films, book):
    shelf.memberships.create(user=people["sam"], role="viewer")
    order = [key(shelf), "lately", key(films), "loans", "going"]
    answer = robin.post(ARRANGE, {"part": order, "show": [key(shelf), "lately", "loans", "going"]})
    assert answer.url == "/"
    page = robin.get("/")
    assert [part.key for part in page.context["parts"]] == [key(shelf), "lately"]
    # What is left out can still be opened from here.
    assert page.context["left_out"] == [films]
    assert reverse("collection", args=[films.pk]) in page.text
    assert in_list(robin.get(ARRANGE)) == order
    client.force_login(people["sam"])
    assert shown(client) == ["lately", key(shelf)]


def test_a_new_collection_comes_last(robin, people, shelf):
    robin.post(ARRANGE, {"part": ["loans", key(shelf), "lately"], "show": [key(shelf)]})
    new = Collection.objects.create(owner=people["robin"], name="A new one", type=shelf.type)
    assert shown(robin) == [key(shelf), key(new)]


def test_without_scripts_the_buttons_move_a_part_but_keep_nothing(robin, people, shelf, films):
    order = ["going", "lately", "loans", key(films), key(shelf)]
    answer = robin.post(ARRANGE, {"part": order, "show": ["lately"], "move": f"up:{key(shelf)}"})
    assert in_list(answer) == ["going", "lately", "loans", key(shelf), key(films)]
    assert [part.key for part in answer.context["parts"] if part.shown] == ["lately"]
    assert answer.text.count("autofocus") == 1
    for move, same in (("up:going", order), (f"down:{key(shelf)}", order), ("up:nonsense", order), ("", order)):
        assert in_list(robin.post(ARRANGE, {"part": order, "move": move})) == same
    people["robin"].refresh_from_db()
    assert people["robin"].home == {}


def test_back_to_how_it_started(robin, shelf, films):
    robin.post(ARRANGE, {"part": [key(shelf), key(films)], "show": [key(shelf)]})
    assert shown(robin) == [key(shelf)]
    robin.post(ARRANGE, {"reset": "1", "part": [key(shelf)]})
    assert shown(robin) == [key(films), key(shelf)]


def test_only_collections_they_can_see_are_kept(robin, people, shelf):
    secret = Collection.objects.create(owner=people["alex"], name="Alex's secret", type=shelf.type)
    robin.post(ARRANGE, {"part": [key(secret), "nonsense", key(shelf)], "show": [key(secret), key(shelf)]})
    people["robin"].refresh_from_db()
    assert people["robin"].home == {"order": [key(shelf), "going", "lately", "loans"], "hidden": []}
    assert "secret" not in robin.get("/").text + robin.get(ARRANGE).text


def test_a_type_that_is_turned_off_keeps_what_was_chosen(robin, people, shelf, films):
    robin.post(ARRANGE, {"part": [key(films), key(shelf)], "show": [key(shelf)]})
    off = PersonalType.objects.create(user=people["robin"], type=films.type, on=False)
    assert in_list(robin.get(ARRANGE)) == [key(shelf), "going", "lately", "loans"]
    robin.post(ARRANGE, {"part": [key(shelf)], "show": [key(shelf)]})
    off.delete()
    assert shown(robin) == [key(shelf)]


def test_with_every_shelf_left_out_nobody_is_told_to_start_one(robin, shelf):
    robin.post(ARRANGE, {"part": [key(shelf)]})
    page = robin.get("/").text
    assert "Put up your first shelf" not in page
    assert ARRANGE in page


def test_added_lately_leaves_out_what_someone_doesnt_want_here(robin, people, shelf, films, book):
    alien = Item.objects.create(collection=films, title="Alien")

    def lately():
        found = [part for part in robin.get("/").context["parts"] if part.key == "lately"]
        return [item.title for part in found for item in part.has]

    assert lately() == ["Alien", "The Hobbit"]
    robin.post(ARRANGE, {"part": [key(films), "lately", key(shelf)], "show": ["lately", key(shelf)]})
    assert lately() == ["The Hobbit"]
    Item.objects.filter(pk=alien.pk).update(binned_at=timezone.now())
    robin.post(ARRANGE, {"reset": "1"})
    assert lately() == ["The Hobbit"]


def test_in_progress_is_only_ones_own(robin, client, people, shelf, book):
    shelf.memberships.create(user=people["sam"], role="viewer")
    mine = Personal.objects.create(item=book, user=people["robin"], status="reading", pages_read=62)
    assert "page 62 of 310 (20%)" in robin.get("/").text
    client.force_login(people["sam"])
    assert "going" not in shown(client)
    client.force_login(people["robin"])
    mine.status = "read"
    mine.save()
    assert "going" not in shown(client)


def test_in_progress_forgets_what_someone_cant_see_any_more(client, people, shelf, book):
    seat = shelf.memberships.create(user=people["sam"], role="viewer")
    Personal.objects.create(item=book, user=people["sam"], status="reading")
    client.force_login(people["sam"])
    assert "going" in shown(client)
    seat.delete()
    assert "The Hobbit" not in client.get("/").text


def test_on_loan_shows_both_sides(client, people, shelf, book):
    today = timezone.localdate()
    Item.objects.filter(pk=book.pk).update(cover="secret.jpg")
    Loan.objects.create(item=book, borrower=people["sam"], due_on=today + timedelta(days=9))
    client.force_login(people["robin"])
    assert "with Sam" in client.get("/").text
    # Sam holds it, but can't open Robin's collection.
    client.force_login(people["sam"])
    page = client.get("/").text
    assert "The Hobbit" in page
    assert "from Robin" in page
    assert reverse("item", args=[book.pk]) not in page
    client.force_login(people["alex"])
    assert "The Hobbit" not in client.get("/").text
    Loan.objects.update(due_on=today - timedelta(days=2))
    client.force_login(people["robin"])
    assert "2 days late" in client.get("/").text


def test_who_has_it_stays_from_others_who_share(client, people, shelf, book):
    shelf.memberships.create(user=people["alex"], role="viewer")
    Loan.objects.create(item=book, borrower=people["sam"])
    client.force_login(people["alex"])
    assert "loans" not in shown(client)


def test_it_takes_as_many_queries_for_many_things(robin, people, shelf, book):
    def queries():
        with CaptureQueriesContext(connection) as seen:
            robin.get("/")
        return len(seen)

    def more(title):
        item = Item.objects.create(collection=shelf, title=title)
        Personal.objects.create(item=item, user=people["robin"], status="reading")
        Loan.objects.create(item=item, name="Jo")

    more("One")
    queries()
    one = queries()
    for n in range(15):
        more(f"Book {n}")
    assert queries() == one
