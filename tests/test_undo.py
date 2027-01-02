"""Undoing what someone did: right away, later, all of it or one thing or detail, and who may."""

import re
from datetime import timedelta
from decimal import Decimal
from importlib import import_module

import pytest
from django.apps import apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from hoardstuff import siteconfig
from hoardstuff.importing.saving import bring_in
from hoardstuff.inventory import boxes, details, history, places, undoing
from hoardstuff.inventory.models import Action, Collection, CollectionType, Item, ItemChange, PersonalType, Picture
from hoardstuff.lists.models import ThingList
from hoardstuff.plugins import Record
from hoardstuff.tracking.models import Personal


@pytest.fixture
def more(shelf, book, people):
    """The book and two others of Robin's."""
    add = Item.objects.create
    return [
        book,
        add(collection=shelf, title="Dune", maker="Frank Herbert", added_by=people["robin"]),
        add(collection=shelf, title="Emma", maker="Jane Austen", added_by=people["robin"]),
    ]


@pytest.fixture
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


def fresh(item) -> Item:
    return Item.everything.get(pk=item.pk)


def edit(client, item, **values):
    """Sends the form as it is, with these values changed."""
    page = reverse("item_edit", args=[item.pk])
    form = client.get(page).context["form"]
    sent = {name: form[name].value() for name in form.fields if name != "cover_file"} | values
    answer = client.post(page, {name: "" if value is None else value for name, value in sent.items()}, follow=True)
    assert answer.redirect_chain, answer.context["form"].errors
    return answer


def several(client, items, do="change", **values):
    ticked = ",".join(str(item.pk) for item in items)
    return client.post("/several/change/", {"items": ticked, "do": do, "asked": "", **values}, follow=True)


def undo(client, action=None):
    return client.post(reverse("undo", args=[(action or Action.objects.first()).pk]), follow=True)


def says(answer) -> str:
    return " ".join(str(message) for message in answer.context["messages"])


def test_the_buttons_work_with_the_check_of_where_a_form_came_from(people, shelf, book):
    client = Client(enforce_csrf_checks=True)
    client.force_login(people["robin"])

    def press(page, address):
        """Sends the form with this address as it is on the page."""
        form = re.search(rf'<form [^>]*action="{address}"[^>]*>(.*?)</form>', page.text, re.DOTALL)[1]
        return client.post(address, dict(re.findall(r'name="(\w+)" value="([^"]*)"', form)), follow=True)

    def token(address):
        return re.search(r'name="csrfmiddlewaretoken" value="(\w+)"', client.get(address).text)[1]

    edited = reverse("item_edit", args=[book.pk])
    after = client.post(edited, {"title": "Hobbit", "copies": "1", "csrfmiddlewaretoken": token(edited)}, follow=True)
    assert fresh(book).title == "Hobbit"
    after = press(after, reverse("undo", args=[Action.objects.first().pk]))
    assert after.status_code == 200 and fresh(book).title == "The Hobbit"
    press(after, reverse("undo", args=[Action.objects.first().pk]))  # Redo
    assert fresh(book).title == "Hobbit"
    press(client.get(reverse("changes")), reverse("undo", args=[Action.objects.first().pk]))
    assert fresh(book).title == "The Hobbit"
    adding = reverse("item_new", args=[shelf.pk])
    sent = {"save": "1", "title": "Emma", "copies": "1", "csrfmiddlewaretoken": token(adding)}
    added = client.post(adding, sent, headers={"X-Popup": "1"})
    press(added, reverse("undo", args=[Action.objects.first().pk]))
    assert Item.everything.get(title="Emma").binned_at


# ---- right after a change


def test_an_edit_can_be_undone_and_done_again(robin, book, people):
    study = places.from_text("Study", people["robin"])
    answer = edit(robin, book, title="Hobbit", price="9.50", notes="Gift", place=study.pk, condition="good")
    assert ">Undo</button>" in answer.text
    answer = undo(robin)
    assert "Undone." in says(answer) and ">Redo</button>" in answer.text
    now = fresh(book)
    assert (now.title, now.price, now.notes, now.place, now.condition) == ("The Hobbit", None, "", None, "")
    answer = undo(robin)
    assert "Done again." in says(answer) and ">Undo</button>" in answer.text
    now = fresh(book)
    assert (now.title, now.price, now.notes, now.place, now.condition) == (
        "Hobbit", Decimal("9.50"), "Gift", study, "good",
    )  # fmt: skip
    first = Action.objects.last()
    assert first.can_undo  # as if it had never been undone
    assert ">Redo</button>" in undo(robin).text and fresh(book).title == "The Hobbit"
    # Whichever way it went last, only what still counts can be undone.
    assert [action.can_undo for action in Action.objects.order_by("pk")] == [False, True, False, True]
    undo(robin)
    assert [action.can_undo for action in Action.objects.order_by("pk")] == [True, False, True, False, True]


def test_saving_without_a_change_leaves_nothing(robin, book):
    assert ">Undo</button>" not in edit(robin, book).text
    assert not Action.objects.exists() and not ItemChange.objects.exists()


def test_undoing_twice_does_nothing(robin, book):
    edit(robin, book, title="Hobbit")
    action = Action.objects.get()
    undo(robin, action)
    assert "undone already" in says(undo(robin, action))
    assert Action.objects.count() == 2


def test_what_someone_changed_again_since_stays(robin, book):
    edit(robin, book, title="Hobbit", year=1938)
    first = Action.objects.get()
    edit(robin, book, title="There and back again")
    assert "1 was changed again since" in says(undo(robin, first))
    assert (fresh(book).title, fresh(book).year) == ("There and back again", 1937)


def test_a_new_thing_goes_to_the_bin(robin, shelf):
    robin.post(reverse("item_new", args=[shelf.pk]), {"save": 1, "title": "Ubik", "copies": 1})
    ubik = shelf.items.get()
    answer = robin.post(
        reverse("undo", args=[Action.objects.get().pk]), headers={"Referer": f"http://testserver{ubik.href}"}
    )
    assert answer.url == reverse("collection", args=[shelf.pk])  # its page isn't there now
    assert not shelf.items.exists() and fresh(ubik).binned_at
    undo(robin)
    assert shelf.items.get() == ubik


def test_undoing_never_leads_to_another_site(robin, book):
    for elsewhere in ("https://evil.example/changes/", "http://testserver//evil.example/changes/"):
        edit(robin, book, title=f"Hobbit {elsewhere[:5]}")
        action = Action.objects.latest("pk")
        answer = robin.post(reverse("undo", args=[action.pk]), headers={"Referer": elsewhere})
        assert answer.url == reverse("changes")


def test_one_more_copy(robin, book):
    robin.post(reverse("item_one_more", args=[book.pk]))
    undo(robin)
    assert fresh(book).copies == 1


@pytest.mark.parametrize("why", ["bin", "sold"])
def test_removing(robin, book, why):
    robin.post(reverse("item_remove", args=[book.pk]), {"why": why, "to": "Sam" if why == "sold" else ""})
    assert not Item.objects.exists()
    undo(robin)
    assert Item.objects.get().gone_to == ""
    undo(robin)
    assert not Item.objects.exists() and fresh(book).gone == ("sold" if why == "sold" else "")
    assert fresh(book).gone_to == ("Sam" if why == "sold" else "")


def test_removing_some_copies_counts_them_together_again(robin, book, people):
    Item.objects.update(copies=5, price=Decimal("10.01"), notes="All alike")
    robin.post(reverse("item_remove", args=[book.pk]), {"why": "sold", "count": 2})
    assert fresh(book).copies == 3 and Item.everything.count() == 2
    answer = undo(robin)
    now = Item.everything.get()
    assert (now.copies, now.price, now.notes) == (5, Decimal("10.01"), "All alike")
    assert ">Redo</button>" in answer.text
    undo(robin)
    sold = Item.everything.exclude(gone="").get()
    assert (fresh(book).copies, sold.copies, sold.gone) == (3, 2, "sold") and sold.price == Decimal("4.00")
    undo(robin)
    assert Item.everything.get().copies == 5


def test_a_copy_that_differs_by_now_stays_apart(robin, book):
    Item.objects.update(copies=2, condition="good")
    robin.post(reverse("item_apart", args=[book.pk]))
    apart = Item.objects.exclude(pk=book.pk).get()
    Item.objects.filter(pk=apart.pk).update(condition="worn")
    assert "can't be counted together again" in says(undo(robin))
    assert fresh(book).copies == 1 and fresh(apart).copies == 1
    assert Action.objects.get().can_undo  # once they are alike


def test_moving_to_another_collection(robin, book, people):
    other = Collection.objects.create(owner=people["robin"], name="Attic", type=book.collection.type)
    robin.post(reverse("item_move", args=[book.pk]), {"to": other.pk})
    assert (fresh(book).collection, fresh(book).owner) == (other, people["robin"])
    undo(robin)
    assert (fresh(book).collection, fresh(book).owner) == (book.collection, None)


def test_boxes(robin, more, people):
    book, dune, emma = more
    robin.post(reverse("item_contents", args=[book.pk]), {"item": [dune.pk, emma.pk]})
    assert book.contents.count() == 2
    undo(robin)
    assert not book.contents.exists()
    undo(robin)
    robin.post(reverse("item_out", args=[dune.pk]))
    undo(robin)
    assert fresh(dune).box == book


def test_what_is_in_a_box_goes_along(robin, more, people):
    book, dune, _emma = more
    study = places.from_text("Study", people["robin"])
    boxes.fill(book, [dune], by=people["robin"])
    several(robin, [book, dune], place=study.pk)
    assert fresh(dune).place == study and not dune.changes.exists()
    undo(robin)
    assert fresh(dune).place is None and fresh(book).place is None
    robin.post(reverse("item_remove", args=[book.pk]), {"why": "bin"})
    undo(robin)
    assert Item.objects.filter(box=book).get() == dune


def test_what_was_removed_comes_back_to_where_its_box_is_now(robin, more, people):
    """What is in the bin doesn't move or count along with its box."""
    box, dune, _emma = more
    boxes.fill(box, [dune], by=people["robin"])
    other = Collection.objects.create(owner=people["robin"], name="More", type=box.collection.type)
    robin.post(reverse("item_remove", args=[dune.pk]), {"why": "bin"})
    removed = Action.objects.first()
    robin.post(reverse("item_move", args=[box.pk]), {"to": other.pk})
    robin.post(reverse("item_one_more", args=[box.pk]))
    assert (fresh(dune).collection, fresh(dune).copies) == (dune.collection, 1)
    undo(robin, removed)
    back = fresh(dune)
    assert (back.binned_at, back.box, back.collection, back.copies) == (None, box, other, 2)


def test_undoing_an_edit_leaves_a_box_where_it_was_moved_to(robin, more, people):
    """Also when something that was changed with it still is where the box was, in the bin."""
    box, dune, _emma = more
    boxes.fill(box, [dune], by=people["robin"])
    other = Collection.objects.create(owner=people["robin"], name="More", type=box.collection.type)
    several(robin, [box, dune], year=1999)
    changed = Action.objects.first()
    assert fresh(box).year == 1999
    robin.post(reverse("item_remove", args=[dune.pk]), {"why": "bin"})
    robin.post(reverse("item_move", args=[box.pk]), {"to": other.pk})
    undo(robin, changed)
    assert (fresh(box).year, fresh(box).collection) == (1937, other)


def test_the_migration_puts_things_beside_their_box(more, people):
    box, dune, emma = more
    boxes.fill(box, [dune, emma], by=people["robin"])
    other = Collection.objects.create(owner=people["robin"], name="More", type=box.collection.type)
    Item.objects.filter(pk=box.pk).update(collection=other)
    Item.objects.filter(pk=emma.pk).update(binned_at=timezone.now())
    fix = import_module("hoardstuff.inventory.migrations.0025_beside_their_box").put_things_beside_their_box
    fix(apps, connection.schema_editor())
    # What is in the bin goes there once it comes back.
    assert (fresh(dune).collection, fresh(emma).collection) == (other, emma.collection)


def test_a_picture_that_was_taken_away_comes_back(robin, book, picture, media):
    robin.post(reverse("picture_add", args=[book.pk]), {"picture": SimpleUploadedFile("a.png", picture())})
    kept = book.pictures.get()
    assert fresh(book).cover == kept.name
    robin.post(reverse("picture_change", args=[book.pk, kept.pk]), {"remove": 1})
    assert not book.pictures.exists() and not fresh(book).cover
    page = robin.get(reverse("item_cover", args=[book.pk, kept.name]))
    assert page.status_code == 404
    undo(robin)
    assert book.pictures.get() == kept and fresh(book).cover == kept.name
    undo(robin)
    Picture.everything.update(dropped_at=timezone.now() - timedelta(days=31))
    history.forget()
    assert not Picture.everything.exists()
    assert "gone for good" in says(undo(robin, Action.objects.filter(kind="picture").first()))


# ---- many at once


def test_a_change_to_several_things(robin, more, people):
    answer = several(
        robin, more, condition="good", data_format="Paperback", list_in="Beach", status="read", price="3"
    )  # fmt: skip
    assert answer.text.count(">Undo</button>") == 1
    beach, action = ThingList.objects.get(name="Beach"), Action.objects.get()
    assert beach.entries.count() == 3 and Personal.objects.filter(status="read").count() == 3
    edit(robin, more[1], condition="worn")
    answer = undo(robin, action)
    assert "3 things are as they were. 1 was changed again since" in says(answer)
    assert [fresh(item).condition for item in more] == ["", "worn", ""]
    assert [fresh(item).data.get("format") for item in more] == ["Hardcover", None, None]
    assert not beach.entries.exists() and not Personal.objects.exclude(status="").exists()
    undo(robin)
    assert beach.entries.count() == 3 and Personal.objects.filter(status="read").count() == 3
    assert [fresh(item).condition for item in more] == ["good", "worn", "good"]


def test_only_what_is_in_lists(robin, more, people):
    several(robin, more, list_in="Beach")
    beach = ThingList.objects.get(name="Beach")
    order = list(beach.entries.order_by("added_at", "pk").values_list("item", "added_at"))
    robin.post(reverse("list_out", args=[beach.pk, more[0].pk]))
    undo(robin)
    assert sorted(beach.entries.values_list("item", "added_at")) == sorted(order)


def test_removing_and_moving_several(robin, more, people, shelf):
    other = Collection.objects.create(owner=people["robin"], name="Attic", type=shelf.type)
    several(robin, more, do="move", to=other.pk)
    assert other.items.count() == 3
    undo(robin)
    assert shelf.items.count() == 3
    several(robin, more, do="remove", why="bin")
    assert not Item.objects.exists()
    undo(robin)
    assert shelf.items.count() == 3
    several(robin, more, do="remove", why="lost")
    undo(robin)
    assert shelf.items.count() == 3


def test_an_import(robin, people, shelf, book):
    records = [("list", Record(title=f"Book {number}", maker="Someone")) for number in range(5)]
    records.append(("list", Record(title=book.title, maker=book.maker, store="Powell's", owned=True)))
    with history.doing(people["robin"], Action.Kind.IMPORT) as done:
        bring_in(shelf, records, by=people["robin"])
    assert shelf.items.count() == 6 and fresh(book).store == "Powell's"
    undo(robin, done.action)
    assert shelf.items.get() == book and fresh(book).store == ""
    undo(robin)
    assert shelf.items.count() == 6


def test_undoing_an_import_takes_no_more_queries_for_more(people, shelf, django_assert_max_num_queries):
    records = [("list", Record(title=f"Book {number}", maker="Someone")) for number in range(60)]
    with history.doing(people["robin"], Action.Kind.IMPORT) as done:
        bring_in(shelf, records, by=people["robin"])
    with django_assert_max_num_queries(45):
        undoing.undo(people["robin"], list(done.action.changes.select_related("action")), action=done.action)
    assert not shelf.items.exists()


# ---- later, from the history


def test_the_history_puts_one_detail_back(robin, book, people):
    edit(robin, book, title="Hobbit", price="9.50")
    edit(robin, book, price="12")
    page = robin.get(reverse("item_history", args=[book.pk]))
    assert "$9.50" in page.text and "Undo this change" in page.text
    first = book.changes.last()
    robin.post(reverse("item_restore", args=[book.pk]), {"change": first.pk, "path": "price"})
    assert fresh(book).price is None and fresh(book).title == "Hobbit"  # that one, though it was changed since
    robin.post(reverse("item_restore", args=[book.pk]), {"change": first.pk})
    assert fresh(book).title == "The Hobbit"
    assert robin.post(reverse("item_restore", args=[book.pk]), {"change": first.pk, "path": "nope"}).status_code == 404


def test_one_thing_of_many(robin, more):
    several(robin, more, condition="good")
    action = Action.objects.get()
    page = robin.get(reverse("change", args=[action.pk]))
    assert page.text.count(">Undo it for this one<") == 3 and "Undo all of it" in page.text
    one = action.changes.get(item=more[1])
    robin.post(reverse("change_undo_one", args=[action.pk]), {"change": one.pk})
    assert [fresh(item).condition for item in more] == ["good", "", "good"]
    action.refresh_from_db()
    assert action.can_undo
    undo(robin, action)
    assert [fresh(item).condition for item in more] == ["", "", ""]


def test_what_a_source_changed(robin, people, book):
    book.source, book.synced = "openlibrary", {"title": "The Hobbit"}
    book.save()
    with history.doing(people["robin"], Action.Kind.EDIT, book):
        pass
    history.described(book, {"title": ["Hobbit", "The Hobbit"]}, by=None, source="openlibrary")
    change = book.changes.get()
    assert "New from Open Library" in robin.get(reverse("item_history", args=[book.pk])).text
    robin.post(reverse("item_restore", args=[book.pk]), {"change": change.pk})
    # It is theirs from now on, or the source would undo it again.
    assert fresh(book).title == "Hobbit" and fresh(book).edited == ["title"]


def test_recent_changes(robin, more, people):
    several(robin, more, condition="good")
    edit(robin, more[1], title="Dune II")
    page = robin.get(reverse("changes"))
    assert "and 2 more" in page.text and "Dune II" in page.text and "Only yours" not in page.text
    several(robin, more, list_in="Beach")
    assert "3 things" in robin.get(reverse("changes")).text
    assert "3 things were put in Beach" in robin.get(reverse("change", args=[Action.objects.first().pk])).text


def test_the_pages_take_as_many_queries_for_many_things(robin, asks, people, shelf, book):
    several(robin, [book], condition="good")
    one = reverse("change", args=[Action.objects.get().pk])
    few = asks(robin, reverse("changes"), one)
    others = [Item.objects.create(collection=shelf, title=f"Book {number}") for number in range(40)]
    several(robin, [book, *others], condition="worn")
    assert asks(robin, reverse("changes"), reverse("change", args=[Action.objects.first().pk])) <= few + 1


# ---- who may


@pytest.fixture
def shared(shelf, more, people):
    """Robin's books, which Alex manages and Sam adds to."""
    shelf.memberships.create(user=people["alex"], role="manager")
    shelf.memberships.create(user=people["sam"], role="member")
    return more


def test_a_manager_undoes_what_a_member_did(client, people, shared, shelf):
    sams = Item.objects.create(collection=shelf, title="Ubik", owner=people["sam"])
    client.force_login(people["sam"])
    edit(client, sams, title="Ubic")
    action = Action.objects.get()
    client.force_login(people["alex"])
    page = client.get(reverse("changes"))
    assert "by Sam" in page.text and "Ubic" in page.text
    assert "Ubic" not in client.get(reverse("changes"), {"whose": "mine"}).text
    undo(client, action)
    assert fresh(sams).title == "Ubik" and Action.objects.first().by == people["alex"]


def test_nobody_undoes_what_they_could_not_do(client, people, shared, shelf):
    client.force_login(people["robin"])
    several(client, shared, condition="good")
    action = Action.objects.get()
    client.force_login(people["sam"])
    for page in ("change", "undo"):
        ask = client.get if page == "change" else client.post
        assert ask(reverse(page, args=[action.pk])).status_code == 404
    assert "Dune" not in client.get(reverse("changes")).text
    assert fresh(shared[0]).condition == "good"


def test_a_member_undoes_only_their_part(client, people, shared, shelf):
    sams = Item.objects.create(collection=shelf, title="Ubik", owner=people["sam"])
    client.force_login(people["robin"])
    several(client, [*shared, sams], condition="good")
    action = Action.objects.get()
    client.force_login(people["sam"])
    page = client.get(reverse("change", args=[action.pk]))
    assert "Ubik" in page.text and "Dune" not in page.text
    undo(client, action)
    assert fresh(sams).condition == "" and fresh(shared[0]).condition == "good"
    client.force_login(people["robin"])
    undo(client, action)  # the rest is still there to undo
    assert fresh(shared[0]).condition == ""


def test_someone_who_got_it_does_not_learn_what_was_noted_before(client, people, shared, shelf):
    book = shared[0]
    client.force_login(people["robin"])
    edit(client, book, notes="My secret", price="99", title="A title")
    edit(client, book, notes="", price="")
    clearing = Action.objects.first()
    edit(client, book, owner=people["sam"].pk)
    assert "My secret" in client.get(reverse("item_history", args=[book.pk])).text
    client.force_login(people["sam"])
    page = client.get(reverse("item_history", args=[book.pk]))
    assert "A title" in page.text
    assert not any(told in page.text for told in ("My secret", "$99", "99.00"))
    assert "My secret" not in client.get(reverse("change", args=[clearing.pk])).text
    undo(client, clearing)
    change = clearing.changes.get()
    client.post(reverse("item_restore", args=[book.pk]), {"change": change.pk})
    client.post(reverse("item_restore", args=[book.pk]), {"change": change.pk, "path": "notes"})
    assert fresh(book).notes == "" and fresh(book).price is None
    client.force_login(people["alex"])  # who manages it, and knew all along
    assert "My secret" in client.get(reverse("item_history", args=[book.pk])).text


def test_a_place_that_someone_may_not_know_stays_unsaid(client, people, shared, shelf):
    safe = places.from_text("Safe behind the painting", people["robin"])
    client.force_login(people["robin"])
    edit(client, shared[0], place=safe.pk)
    client.force_login(people["alex"])
    page = client.get(reverse("item_history", args=[shared[0].pk]))
    assert "Safe" not in page.text and "Somewhere you can&#x27;t see" in page.text
    assert "somewhere you can't see" in says(undo(client))
    assert fresh(shared[0]).place == safe


def test_a_thing_cannot_go_back_where_someone_may_not_add(client, people, shared, shelf):
    book = shared[0]
    mine = Collection.objects.create(owner=people["sam"], name="Sam's", type=shelf.type)
    Item.objects.filter(pk=book.pk).update(owner=people["sam"])
    client.force_login(people["sam"])
    client.post(reverse("item_move", args=[book.pk]), {"to": mine.pk})
    shelf.memberships.filter(user=people["sam"]).update(role="viewer")
    assert "can't go back to its collection" in says(undo(client))
    assert fresh(book).collection == mine


def test_only_whoever_did_it_hears_of_their_lists(client, people, shared):
    client.force_login(people["alex"])
    several(client, shared, condition="good", list_in="Surprise for Robin")
    action = Action.objects.get()
    client.force_login(people["robin"])
    assert "Surprise" not in client.get(reverse("change", args=[action.pk])).text
    undo(client, action)
    assert ThingList.objects.get().entries.count() == 3 and fresh(shared[0]).condition == ""


# ---- keeping it


def test_it_is_forgotten_after_a_while(robin, book, people):
    edit(robin, book, title="Hobbit")
    old = timezone.now() - timedelta(days=366)
    ItemChange.objects.update(at=old)
    Action.objects.update(at=old)
    edit(robin, book, title="Hobbit 2")
    siteconfig.save("history_days", "0")
    history.forget()
    assert Action.objects.count() == 2
    siteconfig.save("history_days", "365")
    history.forget()
    assert Action.objects.count() == 1 and book.changes.get().values["title"] == ["Hobbit", "Hobbit 2"]


def test_what_someone_did_stays_in_the_history_when_they_leave(client, people, shared):
    client.force_login(people["alex"])
    edit(client, shared[0], title="Hobbit")
    people["alex"].delete()
    assert not Action.objects.exists() and shared[0].changes.get().by is None
    client.force_login(people["robin"])
    page = client.get(reverse("item_history", args=[shared[0].pk]))
    assert "someone who has left" in page.text
    client.post(
        reverse("item_restore", args=[shared[0].pk]), {"change": shared[0].changes.get().pk, "path": "title"}
    )  # fmt: skip
    assert fresh(shared[0]).title == "The Hobbit"


def test_an_export_leaves_out_what_was_noted_about_a_copy(robin, book, people):
    edit(robin, book, title="Hobbit", notes="My secret")
    edit(robin, book, notes="")
    made = robin.get(reverse("export_file"), {"collection": book.collection_id, "format": "json"})
    text = b"".join(made.streaming_content).decode() if made.streaming else made.text
    assert "The Hobbit" in text and "My secret" not in text


def test_an_export_leaves_out_what_was_private_before_someone_got_it(client, people, shared, shelf):
    mood = {"key": "my-mood", "label": "Mood", "kind": "text", "private": True}
    PersonalType.objects.create(user=people["robin"], type=shelf.type, fields=[mood])
    book = shared[0]
    for data in ({"my-mood": "Gloomy"}, {}):
        book = Item.objects.get(pk=book.pk)
        with details.changing(book, by=people["robin"]):
            book.data = data
    for name, told in (("robin", True), ("sam", False)):
        client.force_login(people[name])
        made = client.get(reverse("export_file"), {"collection": shelf.pk, "format": "json"})
        text = b"".join(made.streaming_content).decode() if made.streaming else made.text
        assert ("Gloomy" in text) == told
        if told:
            edit(client, book, owner=people["sam"].pk)


def test_a_type_without_details(robin, people):
    kind = CollectionType.objects.create(name="Mugs", slug="mugs", noun="mug", created_by=people["robin"])
    mug = Item.objects.create(
        collection=Collection.objects.create(owner=people["robin"], name="M", type=kind), title="A"
    )
    edit(robin, mug, title="B")
    undo(robin)
    assert fresh(mug).title == "A"
