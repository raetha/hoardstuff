"""People in a family who don't sign in, such as small children, and how they start to."""

import re

import pytest
from django.urls import reverse

from hoardstuff.accounts import addresses
from hoardstuff.accounts.models import User
from hoardstuff.groups import looking_after
from hoardstuff.groups.models import Group
from hoardstuff.importing.restoring import Sharing
from hoardstuff.inventory.forms import ShareForm
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lending import loans
from hoardstuff.lending.models import BorrowRequest
from hoardstuff.lists.showing import may_open

NEW = {"new_password1": "another-long-one", "new_password2": "another-long-one"}
LET_IN = {"username": "kim", "address": "kim@example.org"}


@pytest.fixture
def kim(family):
    return looking_after.add(family, "Kim")


@pytest.fixture
def films(people, family):
    """Sam's collection, which belongs to the whole family. Alex manages that."""
    made = Collection.objects.create(
        owner=people["sam"], name="Films", type=CollectionType.objects.get(slug="dvds"), joint=True
    )
    made.memberships.create(group=family, role="member")
    return made


@pytest.fixture
def alex(client, people):
    client.force_login(people["alex"])
    return client


def _now(person) -> User:
    return User.objects.get(pk=person.pk)


def test_a_manager_adds_someone_by_name_and_gives_them_a_thing(alex, people, family, films):
    alex.post(reverse("kept_add", args=[family.pk]), {"kept-name": "Kim"})
    kim = User.objects.get(name="Kim")
    assert kim.looked_after and not kim.is_active and not kim.has_usable_password() and not kim.has_address
    assert family.people.filter(user=kim, manager=False).exists()
    page = alex.get(reverse("group", args=[family.pk])).text
    assert "Kim" in page and kim.username not in page

    film = Item.objects.create(collection=films, title="Totoro")
    alex.post(reverse("item_edit", args=[film.pk]), {"title": "Totoro", "copies": "1", "owner": kim.pk})
    film.refresh_from_db()
    assert film.owner == kim


def test_only_a_familys_managers_add_someone(client, people, family):
    add = reverse("kept_add", args=[family.pk])
    client.force_login(people["sam"])
    assert client.post(add, {"kept-name": "Kim"}).status_code == 403
    client.force_login(people["robin"])
    assert client.post(add, {"kept-name": "Kim"}).status_code == 404
    Group.objects.update(kind="friends")
    client.force_login(people["alex"])
    assert client.post(add, {"kept-name": "Kim"}).status_code == 403
    assert User.objects.count() == 3


def test_a_family_has_so_many(alex, family, monkeypatch):
    monkeypatch.setattr(looking_after, "MOST", 1)
    for name in ("Kim", "Lee"):
        alex.post(reverse("kept_add", args=[family.pk]), {"kept-name": name})
    assert User.objects.filter(looked_after=True).count() == 1


def test_there_is_no_way_in(client, alex, people, kim, outbox):
    """Not even with a password or a link that someone made in another way."""
    kim.set_password("a-long-secret")
    kim.save()
    for action in ("link", "email_link", "enable", "admin", "two_step_off"):
        assert alex.post(reverse("person_action", args=[kim.pk]), {"action": action}).status_code == 404
    client.logout()
    client.post(reverse("login"), {"username": kim.username, "password": "a-long-secret"})
    assert "_auth_user_id" not in client.session
    client.post(reverse("forgot"), {"who": kim.username})
    assert not outbox
    link = addresses._password_link(kim, addresses.SHOWN).removeprefix("https://hoard.example.org")
    assert client.get(link).status_code == 410
    assert not _now(kim).is_active


def test_only_the_family_can_pick_them(client, people, kim, films, shelf):
    def offered(person, page):
        client.force_login(person)
        return "Kim" in client.get(page).text

    own = Collection.objects.create(owner=people["alex"], name="Toys", type=films.type)
    assert f"u{kim.pk}" in ShareForm(collection=own).found
    assert f"u{kim.pk}" not in ShareForm(collection=shelf).found  # Robin isn't in the family
    assert not offered(people["robin"], reverse("groups"))  # and nobody can ask them to join anything


def test_who_looks_after_them_moves_their_things(client, people, kim, films):
    film = Item.objects.create(collection=films, title="Totoro", owner=kim)
    toys = Collection.objects.create(owner=people["alex"], name="Kim's", type=films.type)
    assert film.can_move(people["alex"]) and not film.can_move(people["sam"])  # who owns the collection
    for name in ("alex", "sam"):  # what can go on a list for others is the same
        shelves = [films]
        found = Item.objects.filter(may_open(people[name], shelves)).filter(pk=film.pk).exists()
        assert found == (name == "alex" or films.owner == people[name])
    client.force_login(people["alex"])
    client.post(reverse("item_move", args=[film.pk]), {"to": toys.pk})
    film.refresh_from_db()
    assert (film.collection, film.owner) == (toys, kim)


def test_who_looks_after_them_answers_for_them(client, people, kim, films, family):
    film = Item.objects.create(collection=films, title="Totoro", owner=kim)
    assert loans.can_ask(film, people["sam"]) and not loans.can_ask(film, people["alex"])
    assert loans.who_answers(film) == [people["alex"]]
    asked = BorrowRequest.objects.create(item=film, user=people["sam"])
    client.force_login(people["alex"])
    assert "Totoro" in client.get(reverse("loans")).text
    client.post(reverse("request_answer", args=[asked.pk]), {"yes": "1"})
    assert film.loans.get().borrower == people["sam"]


# ---- letting them sign in


def test_they_start_to_sign_in_and_keep_their_things(client, people, kim, films, family, outbox):
    people["alex"].is_staff = False  # a parent, who doesn't run the server
    people["alex"].save()
    client.force_login(people["alex"])
    film = Item.objects.create(collection=films, title="Totoro", owner=kim)
    client.post(reverse("kept_open", args=[kim.pk]), LET_IN)
    now = _now(kim)
    assert now.is_active and not now.looked_after and now.username == "kim"
    assert outbox[0].to == ["kim@example.org"]
    assert "Kim" not in outbox[0].body and "“kim”" not in outbox[0].body  # nothing that someone typed

    link = re.search(r"https://hoard\.example\.org(/\S+)", outbox[0].body)[1]
    client.logout()
    assert client.post(link, NEW).url == "/"
    now = _now(kim)
    assert now.email == "kim@example.org" and now.check_password("another-long-one")
    assert "Totoro" in client.get(reverse("collection", args=[films.pk])).text
    film.refresh_from_db()
    assert film.owner == kim and film.can_move(now) and not film.can_move(people["alex"])

    client.force_login(people["alex"])  # who has no say about them from here on
    for name in ("kept", "kept_open", "kept_delete"):
        assert client.get(reverse(name, args=[kim.pk])).status_code == 404


def test_without_email_there_is_a_link_to_pass_on_and_another_later(alex, kim):
    page = alex.post(reverse("kept_open", args=[kim.pk]), LET_IN).text
    assert "/welcome/" in page
    assert "Password link" in alex.get(reverse("group", args=[kim.group_memberships.get().group_id])).text
    assert "/welcome/" in alex.post(reverse("kept_open", args=[kim.pk]), {"action": "link"}).text
    assert alex.get(reverse("kept_delete", args=[kim.pk])).status_code == 403


def test_a_taken_username_changes_nothing(alex, kim):
    page = alex.post(reverse("kept_open", args=[kim.pk]), LET_IN | {"username": "sam"})
    assert "already has that username" in page.text
    assert _now(kim).looked_after and not _now(kim).is_active


def test_letting_them_in_needs_a_fresh_sign_in(alex, kim):
    session = alex.session
    session["confirmed_at"] = 0
    session.save()
    for page in ("kept_open", "kept_delete"):
        assert alex.post(reverse(page, args=[kim.pk]), LET_IN | {"confirm": "kim"}).url == reverse("confirm")
    assert _now(kim).looked_after


def test_their_name_is_changed(alex, people, kim, family):
    page = reverse("kept", args=[kim.pk])
    assert alex.post(page, {"name": ""}).status_code == 200 and _now(kim).name == "Kim"
    assert alex.post(page, {"name": "Kimberley"}).url == reverse("group", args=[family.pk])
    assert _now(kim).name == "Kimberley" and _now(kim).looked_after


def test_others_are_told_they_dont_exist(client, people, kim):
    for name in ("sam", "robin"):
        client.force_login(people[name])
        for page in ("kept", "kept_open", "kept_delete"):
            assert client.get(reverse(page, args=[kim.pk])).status_code == 404
            assert client.post(reverse(page, args=[kim.pk]), LET_IN).status_code == 404
    assert _now(kim).looked_after


def test_whoever_runs_the_server_can_do_it_too(client, people, kim):
    people["robin"].is_staff = True
    people["robin"].save()
    client.force_login(people["robin"])
    page = client.get(reverse("people")).text
    assert reverse("kept_open", args=[kim.pk]) in page and kim.username not in page
    client.post(reverse("kept_open", args=[kim.pk]), LET_IN)
    assert _now(kim).is_active
    assert client.get(reverse("kept_open", args=[people["sam"].pk])).status_code == 404


# ---- nobody is left without someone who looks after them


def test_a_family_stays_while_someone_is_looked_after(alex, family, kim):
    member = family.people.get(user=kim)
    assert alex.post(reverse("group_person", args=[family.pk]), {"member": member.pk, "remove": 1}).status_code == 403
    assert alex.post(reverse("group_person", args=[family.pk]), {"member": member.pk, "manager": 1}).status_code == 403
    alex.post(reverse("group_delete", args=[family.pk]))
    alex.post(reverse("group", args=[family.pk]), {"name": "Us", "kind": "friends"})
    family.refresh_from_db()
    assert family.is_family and family.people.get(user=kim).manager is False


def test_the_last_who_looks_after_someone_cant_go(client, people, family, kim):
    people["robin"].is_staff = True
    people["robin"].save()
    family.people.filter(user=people["sam"]).delete()
    client.force_login(people["alex"])
    assert "look after Kim" in client.get(reverse("account_delete")).text
    client.post(reverse("account_delete"), {"confirm": "alex"})
    client.force_login(people["robin"])
    client.post(reverse("person_delete", args=[people["alex"].pk]), {"confirm": "alex"})
    assert User.objects.filter(name="Alex").exists()


def test_someone_else_looks_after_them_next(client, people, family, kim):
    people["robin"].is_staff = True
    people["robin"].save()
    client.force_login(people["alex"])
    client.post(reverse("account_delete"), {"confirm": "alex"})
    assert not User.objects.filter(name="Alex").exists()
    assert family.people.get(manager=True).user == people["sam"]


def test_a_collection_never_goes_to_who_cant_open_it(client, people, family, kim, films):
    """Sam's collection with only Kim's things in it goes to who looks after Kim."""
    toys = Collection.objects.create(owner=people["sam"], name="Toys", type=films.type)
    toys.memberships.create(user=kim, role="member")
    bear = Item.objects.create(collection=toys, title="Bear", owner=kim)
    client.force_login(people["sam"])
    client.post(reverse("account_delete"), {"confirm": "sam"})
    toys.refresh_from_db()
    bear.refresh_from_db()
    assert toys.owner == people["alex"] and bear.owner == kim


@pytest.mark.parametrize("answer", ["keep", "delete"])
def test_their_things_go_or_stay_when_they_are_deleted(alex, people, kim, films, answer):
    film = Item.objects.create(collection=films, title="Totoro", owner=kim)
    own = Collection.objects.create(owner=people["alex"], name="Toys", type=films.type)
    own.memberships.create(user=kim, role="member")
    toy = Item.objects.create(collection=own, title="Bear", owner=kim)
    page = reverse("kept_delete", args=[kim.pk])
    assert "Kim" in alex.get(page).text and kim.username not in alex.get(page).text
    alex.post(page, {"confirm": "wrong", "things": answer})
    assert User.objects.filter(pk=kim.pk).exists()
    assert alex.post(page, {"confirm": "kim", "things": answer}).status_code == 302
    assert not User.objects.filter(pk=kim.pk).exists()
    left = {item.pk: item.owner for item in Item.objects.all()}
    assert left == ({film.pk: people["alex"], toy.pk: people["alex"]} if answer == "keep" else {})
    assert films.owner == people["sam"]


def test_an_export_brings_their_things_back(people, kim, family):
    assert Sharing(people["alex"]).people["Kim"] == kim
    assert "Kim" not in Sharing(people["robin"]).people
