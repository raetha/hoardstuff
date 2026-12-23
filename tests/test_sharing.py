"""Who can do what in shared collections, moving things between them, groups, and public links."""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse

from hoardstuff import siteconfig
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
    assert client.post(reverse("item_delete", args=[book.pk])).status_code == 403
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
    client.post(person, {"member": robin.pk, "remove": "1"})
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
    covers.attach(book, covers.read(picture()))
    book.data["my-from"] = "Aunt Vera"
    book.location, book.notes, book.price, book.owner = "Safe", "Worth a lot", 900, people["robin"]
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
        for private in ("Safe", "Worth a lot", "900", "Aunt Vera", book.identifier, "Whose", "Edit", "Added"):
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


# ---- updating


@pytest.mark.django_db(transaction=True)
def test_sharing_from_before_groups_is_carried_over():
    before = [("inventory", "0003_item_owner"), ("groups", None)]
    newest = MigrationExecutor(connection).loader.graph.leaf_nodes()
    executor = MigrationExecutor(connection)
    executor.migrate(before)
    accounts_now = [node for node in newest if node[0] == "accounts"]
    old = executor.loader.project_state([before[0], *accounts_now]).apps
    accounts, kinds = old.get_model("accounts", "User"), old.get_model("inventory", "CollectionType")
    owner = accounts.objects.create(username="a", name="A", is_staff=True)
    other = accounts.objects.create(username="b", name="B")
    kind, _ = kinds.objects.update_or_create(slug="books", defaults={"name": "Books", "family_on": True})
    shelf = old.get_model("inventory", "Collection").objects.create(owner=owner, name="Ours", type=kind)
    old.get_model("inventory", "Membership").objects.create(collection=shelf, user=other, role="editor")
    MigrationExecutor(connection).migrate(newest)

    now = Collection.objects.get()
    assert now.joint and now.memberships.get().role == "manager"
    family = Group.objects.get()
    assert [kind.slug for kind in family.types.all()] == ["books"]
    assert {member.user.username: member.manager for member in family.people.all()} == {"a": True, "b": False}
