"""Leaving a collection or a group: what comes along, what stays, and fetching it later."""

import pytest
from django.urls import reverse

from hoardstuff.inventory import removing
from hoardstuff.inventory.models import Collection, CollectionType, Item, PersonalType, Place


@pytest.fixture
def films(people, family):
    """Alex's collection, which belongs to the whole family."""
    made = Collection.objects.create(
        owner=people["alex"], name="Films", type=CollectionType.objects.get(slug="dvds"), joint=True
    )
    made.memberships.create(group=family, role="member")
    return made


def _put(shelf, title, owner=None, **more):
    return Item.objects.create(collection=shelf, title=title, owner=owner, **more)


def _leave(client, person, what, **answers):
    client.force_login(person)
    name = "collection_leave" if isinstance(what, Collection) else "group_leave"
    return client.post(reverse(name, args=[what.pk]), answers, follow=True)


def _titles(shelf):
    return sorted(shelf.items.values_list("title", flat=True))


def test_leaving_a_group_takes_your_things_to_a_new_collection(client, people, family, films):
    sam = people["sam"]
    _put(films, "Heat", sam, price=5), _put(films, "Alien", added_by=sam), _put(films, "Big", people["alex"])
    client.force_login(sam)
    page = client.get(reverse("group_leave", args=[family.pk]))
    assert "Where to put your 1 disc from Films" in page.text
    assert page.context["form"][f"things-{films.pk}"].value() == "new"
    assert family.people.filter(user=sam).exists()  # looking changes nothing

    done = _leave(client, sam, family, **{f"things-{films.pk}": "new"})
    assert "You left The family. 1 disc is in DVDs" in done.text
    made = Collection.objects.get(owner=sam)
    assert _titles(made) == ["Heat"] and not made.joint and not made.shared_with
    assert made.items.get().price == 5 and made.items.get().owner == sam
    assert _titles(films) == ["Alien", "Big"]
    assert not family.people.filter(user=sam).exists()


def test_an_answer_is_needed_and_has_to_be_one_that_was_offered(client, people, family, films, shelf):
    sam = people["sam"]
    _put(films, "Heat", sam)
    others = Collection.objects.create(owner=people["robin"], name="Robin's", type=films.type)
    books = Collection.objects.create(owner=sam, name="Books", type=shelf.type)
    for answer in ({}, *({f"things-{films.pk}": to} for to in (others.pk, books.pk, films.pk, "x"))):
        _leave(client, sam, family, **answer)
        assert family.people.filter(user=sam).exists() and _titles(films) == ["Heat"]


def test_what_stays_can_be_fetched_later(client, people, family, films):
    sam = people["sam"]
    _put(films, "Heat", sam)
    done = _leave(client, sam, family, **{f"things-{films.pk}": "stay"})
    assert _titles(films) == ["Heat"]
    assert "Things you left behind" in done.text and "1 disc in <strong>Films</strong>" in done.text
    url = reverse("collection_leave", args=[films.pk])
    assert client.get(reverse("collection", args=[films.pk])).status_code == 404
    page = client.get(url)
    assert "Stay there" not in page.text

    mine = Collection.objects.create(owner=sam, name="Mine", type=films.type)
    assert client.get(url).context["form"][f"things-{films.pk}"].value() == str(mine.pk)
    assert "1 disc is in Mine now." in _leave(client, sam, films, **{f"things-{films.pk}": mine.pk}).text
    assert _titles(mine) == ["Heat"]
    assert client.get(url).status_code == 404  # nothing of Sam's is in there any more
    assert "left behind" not in client.get(reverse("groups")).text


def test_leaving_a_collection_shared_with_one_person(client, people, shelf, book):
    sam = people["sam"]
    shelf.memberships.create(user=sam, role="viewer")
    client.force_login(sam)
    url = reverse("collection_leave", args=[shelf.pk])
    assert url in client.get(reverse("collection", args=[shelf.pk])).text
    assert "Your things" not in client.get(url).text  # nothing to ask
    assert "You left Robin&#x27;s books." in _leave(client, sam, shelf).text
    assert not shelf.memberships.exists() and _titles(shelf) == ["The Hobbit"]
    client.force_login(people["robin"])
    assert url not in client.get(reverse("collection", args=[shelf.pk])).text
    assert client.post(url).status_code == 403


def test_someone_in_a_group_is_sent_to_the_group(client, people, family, films):
    heat = _put(films, "Heat", people["sam"])
    films.memberships.create(user=people["sam"], role="viewer")
    page = _leave(client, people["sam"], films, **{f"things-{films.pk}": "new"})
    assert reverse("group_leave", args=[family.pk]) in page.text
    heat.refresh_from_db()
    assert heat.collection == films and films.memberships.count() == 2


def test_only_what_is_out_of_sight_afterwards_is_asked_about(client, people, family, films):
    sam = people["sam"]
    _put(films, "Heat", sam)
    films.memberships.create(user=sam, role="viewer")
    own = Collection.objects.create(owner=sam, name="Sam's own", type=films.type)
    own.memberships.create(group=family, role="viewer")
    client.force_login(sam)
    page = client.get(reverse("group_leave", args=[family.pk]))
    assert not page.context["form"].fields and "Sam&#x27;s own" in page.text
    _leave(client, sam, family)
    assert client.get(reverse("collection", args=[films.pk])).status_code == 200


def test_the_only_manager_stays(client, people, family):
    assert "needs someone who manages it" in _leave(client, people["alex"], family).text
    assert family.people.count() == 2


def test_nothing_is_shown_to_others_unless_chosen(client, people, family, films):
    sam = people["sam"]
    _put(films, "Heat", sam)
    shown = Collection.objects.create(owner=sam, name="A", type=films.type, public_token="abc")
    shared = Collection.objects.create(owner=sam, name="B", type=films.type)
    shared.memberships.create(user=people["robin"])
    client.force_login(sam)
    url, name = reverse("group_leave", args=[family.pk]), f"things-{films.pk}"
    page = client.get(url)
    assert page.context["form"][name].value() == "new"
    assert "A, which has a public link" in page.text and "B, shared with Robin" in page.text
    _leave(client, sam, family, **{name: shown.pk})
    assert _titles(shown) == ["Heat"]


def test_two_collections_of_one_type_end_up_in_one(client, people, family, films):
    sam = people["sam"]
    more = Collection.objects.create(owner=people["alex"], name="More", type=films.type)
    more.memberships.create(group=family, role="member")
    _put(films, "Heat", sam), _put(more, "Alien", sam)
    PersonalType.objects.create(user=sam, type=films.type, on=False)
    _leave(client, sam, family, **{f"things-{one.pk}": "new" for one in (films, more)})
    assert _titles(Collection.objects.get(owner=sam)) == ["Alien", "Heat"]
    assert PersonalType.objects.get(user=sam).on is None  # or the new collection would be hidden


def test_boxes_and_what_was_removed_come_along(client, people, family, films):
    sam, alex = people["sam"], people["alex"]
    box = _put(films, "Box", sam)
    inside = _put(films, "Inside", box=box)
    sold, binned = _put(films, "Sold", sam), _put(films, "Binned", sam)
    removing.let_go(sold, "sold", got=3), removing.put_in_bin(binned, by=sam)
    # In the bin on its own, while its box went to Alex.
    theirs = _put(films, "Alex's box", alex)
    apart = _put(films, "Apart", box=theirs)
    removing.put_in_bin(apart, by=alex)
    Item.everything.filter(pk=apart.pk).update(owner=sam)
    client.force_login(sam)
    assert "3 of them are in the bin" in client.get(reverse("group_leave", args=[family.pk])).text

    _leave(client, sam, family, **{f"things-{films.pk}": "new"})
    made = Collection.objects.get(owner=sam)
    assert set(made.items(manager="everything").all()) == {box, inside, sold, binned, apart}
    inside.refresh_from_db()
    assert inside.box == box
    apart = Item.everything.get(pk=apart.pk)
    removing.put_back(apart)
    apart.refresh_from_db()
    assert (apart.collection, apart.owner, apart.box) == (made, sam, None)
    assert _titles(films) == ["Alex's box"]


def test_the_familys_places_stay_and_your_own_come_along(client, people, family, films):
    sam = people["sam"]
    attic, desk = Place.objects.create(name="Attic", family=family), Place.objects.create(name="Desk", user=sam)
    heat, alien = _put(films, "Heat", sam, place=attic), _put(films, "Alien", sam, place=desk)
    _leave(client, sam, family, **{f"things-{films.pk}": "new"})
    heat.refresh_from_db(), alien.refresh_from_db()
    assert (heat.place, alien.place) == (None, desk)


def test_fields_the_owner_added_come_along(client, people, shelf):
    sam = people["sam"]
    fields = [
        {"key": "my-mark", "label": "Mark", "kind": "text", "private": True},
        {"key": "my-unused", "label": "Unused", "kind": "text"},
    ]
    PersonalType.objects.create(user=people["robin"], type=shelf.type, fields=fields)
    share = shelf.memberships.create(user=sam, role="member")
    dune = _put(shelf, "Dune", sam, data={"my-mark": "XK77"})
    share.delete()  # Robin stopped sharing
    _leave(client, sam, shelf, **{f"things-{shelf.pk}": "new"})
    assert [field["key"] for field in PersonalType.objects.get(user=sam).fields] == ["my-mark"]
    dune.refresh_from_db()
    assert "xk77" in dune.private_text and "xk77" not in dune.search_text
