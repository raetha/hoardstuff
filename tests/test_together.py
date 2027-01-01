"""What several people do at the same moment, one step at a time. scripts/test_together.py has them really do it at
once."""

import json
import re
from datetime import timedelta
from html import unescape

import pytest
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import F
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from hoardstuff import siteconfig
from hoardstuff.accounts.models import User
from hoardstuff.inventory import history, places, removing
from hoardstuff.inventory.models import Action, Collection, Item, Membership, PersonalType, Place
from hoardstuff.lending.models import BorrowRequest, Loan
from hoardstuff.tracking.models import Personal

pytestmark = pytest.mark.django_db


@pytest.fixture
def shared(shelf, people):
    """Robin's books, which Sam changes too."""
    shelf.memberships.create(user=people["sam"], role=Membership.Role.MANAGER)
    return shelf


@pytest.fixture
def sam(shared, people):
    """A browser that Sam is signed in with."""
    client = Client()
    client.force_login(people["sam"])
    return client


def opened(client, page: str, name: str = "form") -> dict:
    """What the form on a page sends when nobody touches it."""
    answer = client.get(page)
    form = answer.context[name]
    sent = {}
    for field in form:
        value = field.value()
        if value not in (None, False) and field.name != "cover_file":
            sent[field.name] = value
    # As the page has it, and not only the form.
    found = re.search(r'name="as_opened" type="hidden" value="([^"]*)"', answer.content.decode())
    return sent | {"as_opened": unescape(found[1])}


def now(thing):
    return type(thing)._base_manager.get(pk=thing.pk)


def errors(answer) -> dict:
    return {name: " ".join(said) for name, said in answer.context["form"].errors.items()}


@pytest.fixture
def meanwhile(monkeypatch):
    """Does something just before what is asked for next is held, as if someone else was a moment quicker."""

    def do(work):
        real, waiting = history._now_there, [work]

        def held(numbers):
            if waiting:
                waiting.pop()()
            return real(numbers)

        monkeypatch.setattr(history, "_now_there", held)

    return do


# ---- saving only what was changed


def test_saving_leaves_what_someone_else_changed(book):
    mine, theirs = now(book), now(book)
    theirs.maker = "J. R. R. Tolkien, Alan Lee"
    theirs.save()
    mine.year = 1938
    mine.save()
    assert (now(book).maker, now(book).year) == ("J. R. R. Tolkien, Alan Lee", 1938)


def test_what_is_changed_in_place_is_saved(book, shelf, people):
    mine = now(book)
    mine.data["pages"] = 311
    mine.save()
    assert now(book).data["pages"] == 311
    person = now(people["robin"])
    person.home["left"] = {"deep": [1]}
    person.save()
    person.home["left"]["deep"].append(2)
    person.save()
    assert now(person).home == {"left": {"deep": [1, 2]}}


def test_what_was_deleted_is_not_made_again(shelf):
    mine = now(shelf)
    Collection.everything.filter(pk=shelf.pk).delete()
    mine.name = "Ours"
    with pytest.raises(Collection.NotUpdated), transaction.atomic():
        mine.save()
    assert not Collection.everything.exists()


def test_a_copy_is_saved_whole(book):
    other = now(book)
    other.pk, other._state.adding = None, True
    other.save()
    assert other.pk != book.pk and now(other).title == "The Hobbit"


def test_only_some_columns_can_be_read_and_written(book):
    mine = Item.objects.only("year").get(pk=book.pk)
    assert mine.altered == set()
    assert mine.title == "The Hobbit"  # fetched just now
    mine.year = 1951
    assert mine.altered == {"year"}
    mine.refresh_from_db(fields=["year"])
    assert mine.altered == set() and mine.year == 1937


def test_write_is_known_to_the_next_save(book):
    book.write(copies=3)
    book.copies = 1
    book.save()
    assert now(book).copies == 1


# ---- between opening a thing and holding it


def test_what_others_did_since_it_was_opened_stays(robin, book, meanwhile):
    def count():
        Item.objects.filter(pk=book.pk).update(copies=F("copies") + 1, notes="From Kim")

    meanwhile(count)
    robin.post(reverse("item_one_more", args=[book.pk]))
    assert (now(book).copies, now(book).notes) == (3, "From Kim")


def test_what_was_changed_before_it_was_held_stays_too(book, people):
    Item.objects.filter(pk=book.pk).update(year=1951, maker="Tolkien")
    book.maker = "J. R. R."
    with history.doing(people["robin"], Action.Kind.EDIT, book):
        assert (book.maker, book.year) == ("J. R. R.", 1951)
        book.save()
    assert (now(book).maker, now(book).year) == ("J. R. R.", 1951)


@pytest.mark.parametrize("change", ["binned", "deleted", "moved"])
def test_a_thing_that_went_away_is_left_alone(robin, book, people, shelf, meanwhile, change):
    other = Collection.objects.create(owner=people["alex"], name="Alex's", type=shelf.type)
    rows = Item.everything.filter(pk=book.pk)
    meanwhile({
        "binned": lambda: rows.update(binned_at=timezone.now()),
        "deleted": rows.delete,
        "moved": lambda: rows.update(collection=other),
    }[change])  # fmt: skip
    answer = robin.post(reverse("item_one_more", args=[book.pk]))
    assert answer.status_code == 409
    assert "Someone else was quicker" in answer.content.decode()
    assert not Item.everything.filter(copies=2).exists()


def test_a_thing_put_back_is_not_deleted(robin, book, people, meanwhile):
    removing.put_in_bin(book, by=people["robin"])
    meanwhile(lambda: removing.put_back(now(book)))
    assert robin.post(reverse("item_delete", args=[book.pk])).status_code == 409
    assert Item.everything.filter(pk=book.pk).exists()


def test_a_box_that_moved_gets_nothing(robin, shelf, book, people, meanwhile):
    box = Item.objects.create(collection=shelf, title="Box", added_by=people["robin"])
    other = Collection.objects.create(owner=people["robin"], name="More", type=shelf.type)
    meanwhile(lambda: Item.objects.filter(pk=box.pk).update(collection=other))
    assert robin.post(reverse("item_contents", args=[box.pk]), {"item": book.pk}).status_code == 409
    assert now(book).box_id is None


def test_putting_back_makes_no_box_in_a_box(shelf, book):
    box, around = (Item.objects.create(collection=shelf, title=title) for title in ("Box", "Crate"))
    book.box = box
    book.save()
    book.write(binned_at=timezone.now())
    box.box = around
    box.save()
    removing.put_back(now(book))
    assert now(book).box_id is None and now(book).binned_at is None


# ---- a form that was open meanwhile


def test_two_change_different_details(robin, sam, book):
    page = reverse("item_edit", args=[book.pk])
    mine, theirs = opened(robin, page), opened(sam, page)
    sam.post(page, theirs | {"maker": "Tolkien", "data_pages": 320, "signed": "on"})
    answer = robin.post(page, mine | {"year": 1938, "notes": "First print"})
    assert answer.status_code == 302, errors(answer)
    book = now(book)
    assert (book.maker, book.year, book.data["pages"], book.signed) == ("Tolkien", 1938, 320, True)
    assert book.notes == "First print"


def test_two_change_the_same_detail(robin, sam, book):
    page = reverse("item_edit", args=[book.pk])
    mine, theirs = opened(robin, page), opened(sam, page)
    sam.post(page, theirs | {"year": 1951, "maker": "Tolkien", "data_format": "Paperback"})
    answer = robin.post(page, mine | {"year": 1938, "data_format": "Ebook"})
    assert answer.status_code == 200
    assert errors(answer) == {
        "year": "Someone changed this to “1951” while you had it open. Save again to keep yours.",
        "data_format": "Someone changed this to “Paperback” while you had it open. Save again to keep yours.",
    }
    assert now(book).year == 1951
    # What was typed is still there, and so is what the other one saved.
    form = answer.context["form"]
    assert (form["year"].value(), form["maker"].value()) == ("1938", "Tolkien")
    again = {field.name: field.value() for field in form if field.value() not in (None, False)}
    found = re.search(r'name="as_opened" type="hidden" value="([^"]*)"', answer.content.decode())
    answer = robin.post(page, again | {"as_opened": unescape(found[1])})
    assert answer.status_code == 302
    assert (now(book).year, now(book).maker, now(book).data["format"]) == (1938, "Tolkien", "Ebook")


def test_both_say_the_same(robin, sam, book):
    page = reverse("item_edit", args=[book.pk])
    mine, theirs = opened(robin, page), opened(sam, page)
    for client, sent in ((sam, theirs), (robin, mine)):
        assert client.post(page, sent | {"year": 1951}).status_code == 302


def test_what_someone_emptied_stays_empty(robin, sam, book):
    page = reverse("item_edit", args=[book.pk])
    mine, theirs = opened(robin, page), opened(sam, page)
    sam.post(page, theirs | {"maker": ""})
    robin.post(page, mine | {"title": "There and Back Again"})
    assert (now(book).maker, now(book).title) == ("", "There and Back Again")
    mine, theirs = opened(robin, page), opened(sam, page)
    sam.post(page, theirs | {"year": ""})
    answer = robin.post(page, mine | {"year": 1938})
    assert errors(answer) == {"year": "Someone emptied this while you had it open. Save again to keep yours."}


def test_long_notes_come_back_as_a_browser_sends_them(robin, book):
    Item.objects.filter(pk=book.pk).update(notes="One\nTwo")
    page = reverse("item_edit", args=[book.pk])
    mine = opened(robin, page)
    Item.objects.filter(pk=book.pk).update(notes="Three")
    robin.post(page, mine | {"notes": "One\r\nTwo", "year": 1938})
    assert (now(book).notes, now(book).year) == ("Three", 1938)


@pytest.mark.parametrize("text", ["", "x", "[]", "{", "[" * 5000])
def test_a_strange_mark_does_no_harm(robin, book, text):
    page = reverse("item_edit", args=[book.pk])
    answer = robin.post(page, opened(robin, page) | {"as_opened": text, "year": 1938})
    assert answer.status_code == 302 and now(book).year == 1938


def test_what_is_new_was_never_open_elsewhere(robin, shelf):
    page = reverse("item_new", args=[shelf.pk])
    answer = robin.get(f"{page}?title=Emma")
    assert b"as_opened" not in answer.content
    robin.post(page, {"save": 1, "title": "Emma", "copies": 1, "as_opened": "{}"})
    assert Item.objects.filter(title="Emma").exists()


def test_the_settings_of_a_collection(robin, shelf):
    page = reverse("collection_settings", args=[shelf.pk])
    mine, theirs = opened(robin, page), opened(robin, page)
    robin.post(page, theirs | {"joint": "on"})
    robin.post(page, mine | {"name": "Novels"})
    assert (now(shelf).joint, now(shelf).name) == (True, "Novels")


def test_the_fields_of_a_type_count_as_one(robin, shelf):
    page = reverse("type_fields", args=[shelf.type_id])

    def rows(*names):
        return {f"field_{part}": [value for _name in names] for part, value in (
            ("key", ""), ("kind", "text"), ("options", ""), ("private", ""), ("column", ""),
        )} | {"field_label": names}  # fmt: skip

    robin.post(page, rows("Read by"))
    mine = opened(robin, page)
    robin.post(page, rows("Read by", "Gift from"))
    answer = robin.post(page, mine | rows("Read by", "Shelf mark"))
    assert "to: Read by, Gift from. Save again" in str(answer.context["form"].non_field_errors())
    kept = {"field_key": "my-read_by", "field_label": "Read by", "field_kind": "text"}
    answer = robin.post(page, mine | kept | {"field_options": "", "field_private": "", "field_column": ""})
    assert answer.status_code == 302
    fields = PersonalType.objects.get(user__username="robin").fields
    assert [field["label"] for field in fields] == ["Read by", "Gift from"]


def test_what_someone_noted_on_their_phone(robin, book):
    page = reverse("item", args=[book.pk])
    mine = opened(robin, page, "yours")
    save = reverse("personal", args=[book.pk])
    robin.post(save, mine | {"status": "read"})
    robin.post(save, mine | {"rating": 4})
    noted = Personal.objects.get(item=book)
    assert (noted.status, noted.rating) == ("read", 4)


def test_server_settings_that_two_have_open(client, people):
    client.force_login(people["alex"])
    page = reverse("settings")
    was = {f"{row['option'].key}_was": row["was"] for row in client.get(page).context["rows"]}
    mine = {name.removesuffix("_was"): value for name, value in was.items() if value} | was
    siteconfig.save("site_name", "Our hoard")
    client.post(page, mine | {"currency": "EUR"})
    assert (siteconfig.get("site_name"), siteconfig.get("currency")) == ("Our hoard", "EUR")


# ---- people, places and loans


def test_places_never_go_in_a_circle(people):
    robin = people["robin"]
    attic, box = (Place.objects.create(name=name, user=robin) for name in ("Attic", "Box"))
    client = Client()
    client.force_login(robin)
    page = reverse("place_edit", args=[attic.pk])
    mine = opened(client, page)
    Place.objects.filter(pk=box.pk).update(parent=attic)
    answer = client.post(page, mine | {"parent": box.pk})
    assert answer.status_code == 200 and now(attic).parent_id is None


def test_a_place_that_is_gone_takes_nothing(people, book):
    here = Place.objects.create(name="Attic", user=people["robin"])
    Place.objects.filter(pk=here.pk).delete()
    with pytest.raises(places.Clash):
        places.put([book], here)
    with pytest.raises(places.Clash):
        places.from_text("Box", people["robin"], inside=here)


def test_adding_someone_twice(client, people, family, shelf):
    client.force_login(people["alex"])
    family.kind = family.Kind.FRIENDS
    family.save()
    from hoardstuff.groups.views import _bring_in

    for _again in range(2):
        _bring_in(family, people["robin"], people["alex"])
    assert family.people.filter(user=people["robin"]).count() == 1


def test_only_who_still_runs_the_server_changes_who_does(people, client):
    from django.core.exceptions import PermissionDenied

    from hoardstuff.accounts.views import _still_runs_it

    _still_runs_it(people["alex"])
    User.objects.filter(pk=people["alex"].pk).update(is_staff=False)
    with pytest.raises(PermissionDenied):
        _still_runs_it(people["alex"])  # as it was read earlier


def test_a_request_is_answered_once(robin, sam, book, people):
    Item.objects.filter(pk=book.pk).update(copies=2)
    asked = BorrowRequest.objects.create(item=book, user=people["sam"])
    page = reverse("request_answer", args=[asked.pk])
    robin.post(page, {"yes": 1})
    answer = robin.post(page, {"yes": 1}, follow=True)
    assert "Someone else answered that already." in answer.content.decode()
    assert Loan.objects.count() == 1


# ---- what is left


class Said(Exception):
    sqlstate = None


def stuck(number=None, state=None, text="") -> OperationalError:
    error = OperationalError(*([number] if number else []), text)
    error.__cause__ = Said()
    error.__cause__.sqlstate = state
    return error


@pytest.mark.parametrize("error", [
    IntegrityError("UNIQUE constraint failed"), Item.DoesNotExist(), Item.NotUpdated(),
    stuck(1213, text="Deadlock found"), stuck(state="40P01"), stuck(text="database is locked"),
])  # fmt: skip
def test_what_the_database_noticed_is_said_in_plain_words(robin, book, monkeypatch, error):
    def fail(*_args, **_more):
        raise error

    monkeypatch.setattr("hoardstuff.inventory.boxes.take_out", fail)
    answer = robin.post(reverse("item_out", args=[book.pk]))
    assert answer.status_code == 409
    assert "what you did wasn't saved" in answer.content.decode()


def test_other_faults_are_not_hidden(robin, book, monkeypatch):
    def fail(*_args, **_more):
        raise OperationalError("no such table")

    monkeypatch.setattr("hoardstuff.inventory.boxes.take_out", fail)
    with pytest.raises(OperationalError):
        robin.post(reverse("item_out", args=[book.pk]))


def test_the_bin_is_emptied_of_what_is_old(book, shelf):
    young = Item.objects.create(collection=shelf, title="Emma", binned_at=timezone.now())
    book.write(binned_at=timezone.now() - removing.KEPT - timedelta(days=1))
    removing.empty_bin()
    assert list(Item.everything.all()) == [young]


def test_every_form_about_something_shared_says_what_it_showed():
    """A form for changing something that others can change too, whose page forgets to send that, would put back what
    they did."""
    from pathlib import Path

    from django.forms import ModelForm

    import hoardstuff
    from hoardstuff.as_opened import AsOpened

    def below(kind):
        return {kind, *(one for sub in kind.__subclasses__() for one in below(sub))}

    # Only for something new, or for one choice that is made in place.
    fine = {"PersonForm", "NewAccountForm", "SyncedForm", "LetInForm"}
    ours = {one for one in below(ModelForm) if one.__module__.startswith("hoardstuff.")}
    assert {one.__name__ for one in ours if not issubclass(one, AsOpened)} == fine
    pages = Path(hoardstuff.__file__).parent / "templates"
    assert sum("opened }}" in page.read_text() for page in pages.glob("*.html")) == 13


def test_marks_are_small(robin, book):
    Item.objects.filter(pk=book.pk).update(notes="long " * 5000)
    sent = json.loads(opened(robin, reverse("item_edit", args=[book.pk]))["as_opened"])
    assert len(sent["notes"]) == 12 and "maker" in sent and "store" not in sent
