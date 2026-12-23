"""Deleting an account: what goes with it, what stays with others, and who may."""

import pytest
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from hoardstuff.accounts import two_step
from hoardstuff.accounts.models import User
from hoardstuff.connections.models import Connection
from hoardstuff.files import keeping
from hoardstuff.files.models import StoredFile
from hoardstuff.groups.models import Group
from hoardstuff.importing.models import Upload
from hoardstuff.inventory import covers
from hoardstuff.inventory.models import Collection, CollectionType, Item, PersonalType, Place
from hoardstuff.tracking.models import Link, OutsideId, Personal, Synced

URL = "/account/delete/"


@pytest.fixture(autouse=True)
def _files(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def films(people, family):
    """Sam's collection, which belongs to the whole family."""
    made = Collection.objects.create(
        owner=people["sam"], name="Films", type=CollectionType.objects.get(slug="dvds"), joint=True
    )
    made.memberships.create(group=family, role="member")
    return made


def _put(shelf, title, owner=None, **more):
    return Item.objects.create(collection=shelf, title=title, owner=owner, **more)


def _leave(client, person, **answers):
    client.force_login(person)
    return client.post(URL, {"confirm": person.username, **answers})


def _gone(person) -> bool:
    return not User.objects.filter(pk=person.pk).exists()


def test_everything_of_theirs_goes(client, people, shelf, book, django_capture_on_commit_callbacks):
    robin = people["robin"]
    picture = covers.add(book, Image.new("RGB", (400, 600)), by=robin)
    kind = CollectionType.objects.create(slug="kits", name="Kits", noun="kit", created_by=robin)
    Collection.objects.create(owner=robin, name="Kits", type=kind)
    study = Place.objects.create(name="Study", user=robin)
    Place.objects.create(name="Shelf", parent=study, user=robin)
    Personal.objects.create(item=book, user=robin, rating=4)
    OutsideId.objects.create(item=book, user=robin, service="trakt", remote_id="1")
    Link.objects.create(connection=Connection.objects.create(service="trakt", user=robin, secret="token"))
    upload = Upload.objects.create(user=robin, collection=shelf, names=["a.csv"])
    upload.keep([SimpleUploadedFile("a.csv", b"Title")])
    receipt = keeping.add(book, SimpleUploadedFile("a.pdf", b"%PDF-1.7"), by=robin, what="receipt").file
    paper = keeping.path(receipt.name)
    assert default_storage.exists(covers.path(picture.name)) and default_storage.exists(paper)

    with django_capture_on_commit_callbacks(execute=True):
        answer = _leave(client, robin)
    assert answer.url == reverse("login")
    assert _gone(robin)
    for model in (Collection, Item, Place, Personal, OutsideId, Connection, Link, Upload, StoredFile):
        assert not model.objects.exists(), model
    assert not CollectionType.objects.filter(pk=kind.pk).exists()
    assert not default_storage.exists(covers.path(picture.name)) and not default_storage.exists(paper)
    assert not upload.folder.exists()
    assert client.get(reverse("home")).status_code == 302
    assert "are deleted" in client.get(reverse("login")).text


def test_their_things_leave_shared_collections_and_other_peoples_stay(client, people, shelf, book):
    sam = people["sam"]
    shelf.memberships.create(user=sam, role="member")
    _put(shelf, "Dune", sam)
    Personal.objects.create(item=book, user=sam, rating=4)
    added = covers.add(book, Image.new("RGB", (400, 600)), by=sam)
    client.force_login(sam)
    page = client.get(URL).text
    assert "Your 1 book in <strong>Robin&#x27;s books</strong>, which Robin shares with you." in page
    _leave(client, sam)
    assert list(shelf.items.all()) == [book]
    assert not Personal.objects.exists()
    added.refresh_from_db()
    assert added.added_by is None


def test_a_collection_with_other_peoples_things_goes_to_one_of_them(client, people, shelf, book):
    alex, sam = people["alex"], people["sam"]
    shelf.memberships.create(user=sam, role="member")
    shelf.memberships.create(user=alex, role="manager")
    dune = _put(shelf, "Dune", sam)
    link = Link.objects.create(connection=Connection.objects.create(service="hardcover", user=people["robin"]))
    Synced.objects.create(link=link, collection=shelf)
    client.force_login(people["robin"])
    assert "It goes to Alex." in client.get(URL).text
    _leave(client, people["robin"])
    shelf.refresh_from_db()
    assert shelf.owner == alex  # who could change everything in it already
    assert list(shelf.items.all()) == [dune]
    assert [share.user for share in shelf.memberships.all()] == [sam]
    assert not Synced.objects.exists()  # Robin's account elsewhere doesn't come along


def test_someone_who_can_only_look_is_given_nothing(client, people, shelf, book):
    shelf.memberships.create(user=people["alex"], role="viewer")
    shelf.memberships.create(user=people["sam"], role="viewer")
    _put(shelf, "Dune", people["sam"])
    _leave(client, people["robin"])
    shelf.refresh_from_db()
    assert shelf.owner == people["sam"]


def test_everyones_things_stay_when_the_owner_goes(client, people, films):
    sam, alex = people["sam"], people["alex"]
    everyones, own = _put(films, "Alien", added_by=sam), _put(films, "Heat", sam)
    client.force_login(sam)
    assert ", and leave the rest to Alex" in client.get(URL).text
    # The question has to be answered.
    assert "This field is required" in client.post(URL, {"confirm": "sam"}).text
    assert not _gone(sam)

    _leave(client, sam, **{f"things-{films.pk}": "delete"})
    films.refresh_from_db()
    assert films.owner == alex
    assert list(films.items.all()) == [everyones]
    assert not Item.objects.filter(pk=own.pk).exists()


def test_things_can_be_left_to_someone_in_the_family(client, people, family, films, shelf):
    sam, alex = people["sam"], people["alex"]
    heat = _put(films, "Heat", sam, price=5, place=Place.objects.create(name="Attic", user=sam))
    books = Collection.objects.create(owner=sam, name="Sam's books", type=shelf.type)
    books.memberships.create(group=family, role="viewer")
    dune = _put(books, "Dune")
    answers = {f"things-{films.pk}": alex.pk, f"things-{books.pk}": alex.pk}
    # Only to someone in the family.
    client.force_login(sam)
    refused = client.post(URL, {"confirm": "sam", **answers, f"things-{films.pk}": people["robin"].pk})
    assert refused.status_code == 200 and not _gone(sam)

    _leave(client, sam, **answers)
    assert _gone(sam)
    for thing in (heat, dune):
        thing.refresh_from_db()
        assert thing.belongs_to == alex and thing.collection.owner == alex
    assert (heat.price, heat.place) == (5, None)


def test_things_in_someone_elses_family_collection_can_stay_too(client, people, family):
    alex, sam = people["alex"], people["sam"]
    games = Collection.objects.create(owner=alex, name="Games", type=CollectionType.objects.get(slug="board-games"))
    games.memberships.create(group=family, role="member")
    catan = _put(games, "Catan", sam)
    _leave(client, sam, **{f"things-{games.pk}": alex.pk})
    catan.refresh_from_db()
    assert catan.owner == alex


def test_friends_are_not_asked_about(client, people, shelf, book):
    club = Group.objects.create(name="Club", kind="friends")
    for person, manager in (("robin", True), ("sam", True)):
        club.people.create(user=people[person], manager=manager)
    shelf.memberships.create(group=club, role="member")
    _leave(client, people["robin"])
    assert _gone(people["robin"]) and not Collection.objects.exists()


def test_added_fields_come_along_with_the_things_that_use_them(client, people, shelf, book):
    robin, sam = people["robin"], people["sam"]
    fields = [
        {"key": "my-shelf-mark", "label": "Shelf mark", "kind": "text", "private": True},
        {"key": "my-unused", "label": "Unused", "kind": "text"},
    ]
    PersonalType.objects.create(user=robin, type=shelf.type, fields=fields)
    shelf.memberships.create(user=sam, role="member")
    dune = _put(shelf, "Dune", sam, data={"my-shelf-mark": "XK77"})
    _leave(client, robin)
    assert [field["key"] for field in PersonalType.objects.get(user=sam).fields] == ["my-shelf-mark"]
    dune.refresh_from_db()
    assert "xk77" in dune.private_text and "xk77" not in dune.search_text


def test_a_group_keeps_a_manager_or_goes(client, people, family):
    alex, robin, sam = people["alex"], people["robin"], people["sam"]
    User.objects.filter(pk=sam.pk).update(is_staff=True)
    alone = Group.objects.create(name="Just Alex")
    alone.people.create(user=alex, manager=True)
    Place.objects.create(name="Cellar", family=alone)
    Connection.objects.create(service="tmdb", family=alone, secret="key")
    kitchen = Place.objects.create(name="Kitchen", family=family)
    client.force_login(alex)
    assert "Sam manages it after you" in client.get(URL).text

    chosen = family.people.create(user=robin)
    assert not _gone(alex) and "This field is required" in client.post(URL, {"confirm": "alex"}).text
    _leave(client, alex, **{f"manager-{family.pk}": chosen.pk})
    assert _gone(alex)
    assert [member.user for member in family.people.filter(manager=True)] == [robin]
    assert not Group.objects.filter(pk=alone.pk).exists()
    assert Place.objects.filter(pk=kitchen.pk).exists()


def test_a_type_that_someone_else_uses_stays(client, people):
    kind = CollectionType.objects.create(slug="kits", name="Kits", noun="kit", created_by=people["robin"])
    Collection.objects.create(owner=people["sam"], name="Kits", type=kind)
    _leave(client, people["robin"])
    kind.refresh_from_db()
    assert kind.created_by is None


def test_the_only_one_who_runs_the_server_has_to_hand_it_over(client, people):
    alex, sam = people["alex"], people["sam"]
    client.force_login(alex)
    assert "let someone else run it first" in client.get(URL).text
    client.post(URL, {"confirm": "alex"})
    assert not _gone(alex)
    # Someone who can't sign in doesn't count.
    User.objects.filter(pk=sam.pk).update(is_staff=True, is_active=False)
    client.post(URL, {"confirm": "alex"})
    assert not _gone(alex)
    User.objects.filter(pk=sam.pk).update(is_active=True)
    client.post(URL, {"confirm": "alex"})
    assert _gone(alex)


def test_the_last_account_leaves_the_server_as_new(client, people):
    User.objects.exclude(username="alex").delete()
    client.force_login(people["alex"])
    assert "Nobody else has an account here" in client.get(URL).text
    answer = client.post(URL, {"confirm": "alex"}, follow=True)
    assert answer.request["PATH_INFO"] == reverse("setup")


def test_it_takes_the_username_and_a_recent_sign_in(client, people, monkeypatch):
    robin = people["robin"]
    client.force_login(robin)
    assert "isn&#x27;t your username" in client.post(URL, {"confirm": "sam"}).text
    later = two_step.time.time() + two_step.CONFIRMED_FOR + 1
    monkeypatch.setattr(two_step.time, "time", lambda: later)
    assert client.post(URL, {"confirm": "robin"}).url == reverse("confirm")
    assert client.get(URL).url == reverse("confirm")
    assert not _gone(robin)
    # Confirming leads back to where they were going.
    assert client.post(reverse("confirm"), {"password": "a-long-secret"}).url == URL
    client.post(URL, {"confirm": "Robin"})
    assert _gone(robin)


def test_nothing_is_deleted_when_something_fails(client, people, shelf, book, monkeypatch):
    def fail(person):
        raise RuntimeError

    monkeypatch.setattr("hoardstuff.accounts.leaving._delete_types", fail)
    with pytest.raises(RuntimeError):
        _leave(client, people["robin"])
    assert not _gone(people["robin"])
    assert Item.objects.filter(pk=book.pk).exists()


# ---- deleting someone else's account


def _remove(client, by, person, **answers):
    client.force_login(by)
    return client.post(reverse("person_delete", args=[person.pk]), {"confirm": person.username, **answers})


def test_who_runs_the_server_deletes_an_account_without_seeing_whats_in_it(client, people, shelf, book):
    client.force_login(people["alex"])
    page = client.get(reverse("person_delete", args=[people["robin"].pk])).text
    assert "1 thing of theirs" in page and shelf.name not in page and book.title not in page
    assert _remove(client, people["alex"], people["robin"], confirm="alex").status_code == 200
    assert not _gone(people["robin"])
    assert _remove(client, people["alex"], people["robin"]).url == reverse("people")
    assert _gone(people["robin"]) and not Collection.objects.exists()


@pytest.mark.parametrize(("things", "left"), [("keep", {"Alien", "Big"}), ("delete", {"Big"})])
def test_a_family_keeps_the_things_or_not(client, people, films, things, left):
    _put(films, "Alien", people["sam"])
    _put(films, "Big", people["alex"])
    assert _remove(client, people["alex"], people["sam"], things="").status_code == 200
    _remove(client, people["alex"], people["sam"], things=things)
    assert _gone(people["sam"])
    films.refresh_from_db()
    assert films.owner == people["alex"] and set(films.items.values_list("title", flat=True)) == left


def test_only_who_runs_the_server_deletes_others_and_not_themselves(client, people):
    assert _remove(client, people["sam"], people["robin"]).status_code == 403
    assert _remove(client, people["alex"], people["alex"]).url == URL
    assert not _gone(people["robin"]) and not _gone(people["alex"])
