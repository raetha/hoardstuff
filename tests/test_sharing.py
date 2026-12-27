"""Who can do what in shared collections, moving things between them, groups, and public links."""

import pytest
from django.urls import reverse

from hoardstuff import siteconfig
from hoardstuff.accounts.models import User
from hoardstuff.groups.models import Group
from hoardstuff.inventory import covers
from hoardstuff.inventory.models import Collection, CollectionType, Item, PersonalType


@pytest.fixture
def films(people, family):
    """Sam's collection, which belongs to the whole family."""
    made = Collection.objects.create(
        owner=people["sam"], name="Films", type=CollectionType.objects.get(slug="dvds"), joint=True
    )
    made.memberships.create(group=family, role="member")
    return made


def _can_edit(client, person, item):
    client.force_login(person)
    return client.get(reverse("item_edit", args=[item.pk])).status_code == 200


def test_members_change_only_their_own_things(client, people, shelf, book):
    shelf.memberships.create(user=people["sam"], role="member")
    mine = Item.objects.create(collection=shelf, title="Dune", owner=people["sam"], added_by=people["sam"])
    assert _can_edit(client, people["sam"], mine)
    assert not _can_edit(client, people["sam"], book)
    assert client.post(reverse("item_remove", args=[book.pk])).status_code == 403
    assert _can_edit(client, people["robin"], mine)

    # Being shown less later doesn't take away what is Sam's.
    shelf.memberships.update(role="viewer")
    assert _can_edit(client, people["sam"], mine)
    assert client.get(reverse("item_new", args=[shelf.pk])).status_code == 403


def test_what_a_member_adds_is_theirs(client, people, shelf):
    shelf.memberships.create(user=people["sam"], role="member")
    client.force_login(people["sam"])
    form = {"save": "1", "title": "Dune", "copies": "1", "owner": people["robin"].pk}
    client.post(reverse("item_new", args=[shelf.pk]), form)
    assert shelf.items.get().owner == people["sam"]


def test_a_thing_is_given_to_someone_who_never_signed_in(client, people, shelf, book):
    """Such as a child, whose link to choose a password nobody opened yet."""
    people["robin"].is_staff = True
    people["robin"].save()
    client.force_login(people["robin"])
    client.post(reverse("people"), {"name": "Kim", "username": "kim", "address": "kim@example.org"})
    kim = User.objects.get(username="kim")
    assert kim.invited
    share = {"who": f"u{kim.pk}", "role": "member"}
    client.post(reverse("collection_sharing", args=[shelf.pk]), share)
    assert shelf.memberships.get().user == kim

    client.post(reverse("item_edit", args=[book.pk]), {"title": book.title, "copies": "1", "owner": kim.pk})
    book.refresh_from_db()
    assert book.owner == kim
    assert _can_edit(client, people["robin"], book)  # and can give it to someone else again
    client.post(reverse("item_edit", args=[book.pk]), {"title": book.title, "copies": "1", "owner": people["robin"].pk})
    book.refresh_from_db()
    assert book.belongs_to == people["robin"]


def test_a_family_manager_gives_a_thing_to_someone_else(client, people, films, family):
    family.people.create(user=people["robin"])
    film = Item.objects.create(collection=films, title="Alien", owner=people["sam"], added_by=people["sam"])
    client.force_login(people["alex"])  # manages the family, and the collection is Sam's
    client.post(reverse("item_edit", args=[film.pk]), {"title": "Alien", "copies": "1", "owner": people["robin"].pk})
    film.refresh_from_db()
    assert film.owner == people["robin"]


def test_everyones_things_are_changed_by_managers_and_whoever_added_them(client, people, films, family):
    family.people.create(user=people["robin"])
    film = Item.objects.create(collection=films, title="Alien", added_by=people["robin"])
    assert film.belongs_to is None
    assert _can_edit(client, people["robin"], film)
    assert _can_edit(client, people["alex"], film)  # manages the family
    film.added_by = people["sam"]
    film.save()
    assert not _can_edit(client, people["robin"], film)


def test_a_family_manager_only_looks_where_the_family_only_looks(client, people, films):
    film = Item.objects.create(collection=films, title="Alien", added_by=people["sam"])
    films.memberships.update(role="viewer")
    assert not _can_edit(client, people["alex"], film)


def test_managing_friends_gives_nothing_extra(client, people, films):
    Group.objects.update(kind="friends")
    film = Item.objects.create(collection=films, title="Alien", added_by=people["sam"])
    assert not _can_edit(client, people["alex"], film)


def test_a_group_reaches_only_its_people(client, people, films, family):
    page = reverse("collection", args=[films.pk])
    for name, status in (("alex", 200), ("robin", 404)):
        client.force_login(people[name])
        assert client.get(page).status_code == status
    family.people.filter(user=people["alex"]).delete()
    client.force_login(people["alex"])
    assert client.get(page).status_code == 404


def test_unmarked_things_are_the_collection_owners(client, people, shelf, book):
    shelf.memberships.create(user=people["sam"], role="member")
    Item.objects.create(collection=shelf, title="Dune", owner=people["sam"])
    client.force_login(people["sam"])
    assert "Everyone" not in client.get(reverse("item", args=[book.pk])).text
    page = client.get(reverse("collection", args=[shelf.pk]), {"whose": people["robin"].pk})
    assert [item.title for item in page.context["page"]] == ["The Hobbit"]


# ---- moving


def _move(client, item, to):
    response = client.post(reverse("item_move", args=[item.pk]), {"to": to.pk})
    item.refresh_from_db()
    return response


def test_an_owner_moves_a_thing_into_a_shared_collection_and_back(client, people, films):
    private = Collection.objects.create(owner=people["alex"], name="Mine", type=films.type)
    film = Item.objects.create(collection=private, title="Alien")
    client.force_login(people["alex"])
    assert "Films" in client.get(reverse("item", args=[film.pk])).text
    _move(client, film, films)
    assert (film.collection, film.owner) == (films, people["alex"])
    _move(client, film, private)
    assert (film.collection, film.owner) == (private, people["alex"])


def test_nobody_moves_someone_elses_thing(client, people, films):
    film = Item.objects.create(collection=films, title="Alien", owner=people["sam"])
    private = Collection.objects.create(owner=people["alex"], name="Mine", type=films.type)
    client.force_login(people["alex"])  # may change it, as the family's manager
    assert _move(client, film, private).status_code == 403
    assert film.collection == films


def test_things_move_only_to_where_their_owner_can_add_the_same_type(client, people, films, shelf):
    film = Item.objects.create(collection=films, title="Alien", owner=people["sam"])
    unseen = Collection.objects.create(owner=people["robin"], name="Robin's films", type=films.type)
    books = Collection.objects.create(owner=people["sam"], name="Books", type=shelf.type)
    client.force_login(people["sam"])
    for target in (unseen, books):
        _move(client, film, target)
        assert film.collection == films
    unseen.memberships.create(user=people["sam"], role="viewer")
    _move(client, film, unseen)
    assert film.collection == films


def test_everyones_thing_becomes_the_movers_where_nothing_is_everyones(client, people, films):
    film = Item.objects.create(collection=films, title="Alien")
    private = Collection.objects.create(owner=people["alex"], name="Mine", type=films.type)
    client.force_login(people["alex"])
    _move(client, film, private)
    assert film.owner == people["alex"]


# ---- groups


def test_a_collection_can_start_out_shared_with_a_group(client, people, family):
    client.force_login(people["sam"])
    form = {"name": "Films", "type": CollectionType.objects.get(slug="dvds").pk, "wall": "moss", "group": family.pk}
    client.post(reverse("collection_new"), form)
    made = Collection.objects.get()
    assert made.joint and made.role_of(people["alex"]) == "manager"

    client.force_login(people["robin"])  # not in the family
    client.post(reverse("collection_new"), form)
    assert not Collection.objects.filter(owner=people["robin"], memberships__isnull=False).exists()


def test_groups_are_run_by_their_managers(client, people):
    client.force_login(people["sam"])
    client.post(reverse("groups"), {"name": "Game night", "kind": "friends", "people": [people["robin"].pk]})
    group = Group.objects.get()
    page, person = reverse("group", args=[group.pk]), reverse("group_person", args=[group.pk])
    robin = group.people.get(user=people["robin"])
    assert client.get(page).status_code == 200

    client.force_login(people["alex"])  # runs the server, but isn't in it
    assert client.get(page).status_code == 404
    client.force_login(people["robin"])
    assert client.post(person, {"user": people["alex"].pk}).status_code == 403
    assert client.post(person, {"member": robin.pk, "manager": "1"}).status_code == 403
    assert client.post(page, {"name": "Mine now", "kind": "friends"}).status_code == 403
    assert client.post(reverse("group_delete", args=[group.pk])).status_code == 403
    leave = reverse("group_leave", args=[group.pk])
    assert client.post(person, {"member": robin.pk, "remove": "1"}).url == leave
    assert group.people.filter(user=people["robin"]).exists()  # asked first
    client.post(leave)
    assert not group.people.filter(user=people["robin"]).exists()

    client.force_login(people["sam"])
    client.post(person, {"user": people["alex"].pk})
    assert group.people.count() == 2
    sam = group.people.get(user=people["sam"])
    for change in ({"remove": "1"}, {"manager": "0"}):
        client.post(person, {"member": sam.pk} | change)
        assert group.people.get(user=people["sam"]).manager  # someone has to manage it


def test_sharing_with_a_group_one_is_in(client, people, shelf, family):
    client.force_login(people["robin"])
    url = reverse("collection_sharing", args=[shelf.pk])
    client.post(url, {"who": f"g{family.pk}", "role": "viewer"})  # Robin isn't in it
    assert not shelf.memberships.exists()
    family.people.create(user=people["robin"])
    client.post(url, {"who": f"g{family.pk}", "role": "viewer"})
    assert shelf.memberships.get().group == family
    Item.objects.create(collection=shelf, title="Dune", owner=people["sam"])
    gone = client.post(url, {"member": shelf.memberships.get().pk, "remove": "1"}, follow=True)
    assert "1 book in it still belongs" in gone.text


# ---- the public link


@pytest.fixture
def link(client, people, shelf, book, picture, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    PersonalType.objects.create(
        user=people["robin"], type=shelf.type, fields=[{"key": "my-from", "label": "From", "kind": "text"}]
    )
    covers.show(book, covers.add(book, covers.read(picture())))
    book.data["my-from"] = "Aunt Vera"
    book.location, book.notes, book.price, book.owner = "Safe", "Worth a lot", 913.57, people["robin"]
    book.store, book.signed_by = "Corner shop", "Christopher"
    book.save()
    client.force_login(people["robin"])
    client.post(reverse("collection_public", args=[shelf.pk]))
    client.logout()
    shelf.refresh_from_db()
    return reverse("public", args=[shelf.public_token])


def test_a_public_link_shows_the_collection_but_nothing_private(client, link, shelf, book):
    pages = [f"{link}?view={view}" for view in ("shelf", "covers", "list")]
    pages.append(reverse("public_item", args=[shelf.public_token, book.pk]))
    for url in pages:
        page = client.get(url)
        assert page.status_code == 200 and "The Hobbit" in page.text
        assert "noindex" in page["X-Robots-Tag"]
        assert f"/items/{book.pk}" not in page.text
        for private in (
            "Safe",
            "Corner shop",
            "Christopher",
            "Worth a lot",
            "913.57",  # Not a whole number: cover names are random, and can hold any three digits
            "Aunt Vera",
            book.identifier,
            "Whose",
            "Edit",
            "Added",
        ):
            assert private not in page.text, (url, private)
    assert client.get(reverse("public_cover", args=[shelf.public_token, book.pk, book.cover])).status_code == 200


@pytest.mark.parametrize(("query", "found"), [("hobbit", 1), ("tolkien", 1), ("safe", 0), ("vera", 0), ("worth", 0)])
def test_a_public_search_does_not_give_private_things_away(client, link, query, found):
    assert client.get(link, {"q": query}).context["page"].paginator.count == found


def test_a_public_link_opens_only_its_own_collection(client, link, shelf, films):
    other = Item.objects.create(collection=films, title="Alien")
    assert client.get(reverse("public_item", args=[shelf.public_token, other.pk])).status_code == 404
    assert client.get(reverse("public", args=["x"])).status_code == 404
    assert client.get(reverse("collection", args=[shelf.pk])).status_code == 302


def test_a_public_link_can_be_stopped(client, link, people, shelf):
    siteconfig.save("public_links", "")
    assert client.get(link).status_code == 404
    siteconfig.save("public_links", "true")
    assert client.get(link).status_code == 200
    client.force_login(people["robin"])
    client.post(reverse("collection_public", args=[shelf.pk]), {"stop": "1"})
    client.logout()
    assert client.get(link).status_code == 404


def test_friends_do_not_become_a_family_without_being_asked(client, people):
    club = Group.objects.create(name="Club", kind="friends")
    club.people.create(user=people["alex"], manager=True)
    sam = club.people.create(user=people["sam"])
    client.force_login(people["alex"])
    page = reverse("group", args=[club.pk])
    assert "Others joined" in client.post(page, {"name": "Club", "kind": "family"}).text
    club.refresh_from_db()
    assert club.kind == "friends"
    sam.delete()  # but not the collection that Sam shared
    share = Collection.objects.create(owner=people["sam"], name="Games", type=CollectionType.objects.first())
    share.memberships.create(group=club, role="member")
    assert "Others joined" in client.post(page, {"name": "Club", "kind": "family"}).text
    share.delete()
    client.post(page, {"name": "Club", "kind": "family"})
    club.refresh_from_db()
    assert club.kind == "family"


def test_nobody_is_in_a_family_before_they_say_yes(client, people):
    client.force_login(people["alex"])
    asked = [people["robin"].pk, people["sam"].pk]
    client.post(reverse("groups"), {"name": "Home", "kind": "family", "people": asked})
    home = Group.objects.get()
    answer, person = (reverse(name, args=[home.pk]) for name in ("group_answer", "group_person"))
    assert [one.user for one in home.people.all()] == [people["alex"]]
    assert "answered yet" in client.get(reverse("group", args=[home.pk])).text
    client.post(person, {"user": people["robin"].pk})  # asked already
    assert home.invitations.count() == 2

    client.force_login(people["robin"])
    assert "Join Home?" in client.get("/").text
    assert client.get(reverse("group", args=[home.pk])).status_code == 404
    client.post(answer, {"yes": "1"})
    assert home.people.filter(user=people["robin"], manager=False).exists()
    assert "Join Home?" not in client.get("/").text
    client.post(person, {"asked": home.invitations.get().pk})
    assert home.invitations.exists() and not home.people.filter(user=people["sam"]).exists()  # Robin doesn't manage it

    client.force_login(people["sam"])
    client.post(answer, {"no": "1"})
    assert client.post(answer, {"yes": "1"}).status_code == 404
    assert not home.invitations.exists() and home.people.count() == 2

    client.force_login(people["alex"])
    client.post(person, {"user": people["sam"].pk})
    client.post(person, {"asked": home.invitations.get().pk})
    client.force_login(people["sam"])
    assert client.post(answer, {"yes": "1"}).status_code == 404


def test_a_made_up_share_is_not_found(client, people, shelf):
    client.force_login(people["robin"])
    page = reverse("collection_sharing", args=[shelf.pk])
    assert client.post(page, {"member": "x", "remove": "1"}).status_code == 404
