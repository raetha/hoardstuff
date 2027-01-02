"""What someone in a family may say about things that aren't theirs: where they are now, and no more than that."""

import pytest
from django.urls import reverse

from hoardstuff.groups.models import Group
from hoardstuff.inventory import places
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lending.models import BorrowRequest


@pytest.fixture
def den(family):
    return places.from_text("Home > Den", family)


@pytest.fixture
def attic(family):
    return places.from_text("Home > Attic", family)


@pytest.fixture
def ours(people, family):
    """Alex's films, which the family and Robin, a friend, add to."""
    made = Collection.objects.create(
        owner=people["alex"], name="Films", type=CollectionType.objects.get(slug="dvds"), joint=True
    )
    made.memberships.create(group=family, role="member")
    made.memberships.create(user=people["robin"], role="member")
    return made


@pytest.fixture
def film(ours, people, den):
    """Alex's own film, which the family keeps in the den."""
    return Item.objects.create(
        collection=ours, title="Heat", owner=people["alex"], added_by=people["alex"], place=den, copies=2
    )


def _put(client, item, place):
    return client.post(reverse("item_place", args=[item.pk]), {"to": place.pk})


def _place(item):
    return Item.objects.get(pk=item.pk).place


def _undo(client, item):
    action = item.changes.latest("pk").action
    return client.post(reverse("undo", args=[action.pk]))


def test_the_family_says_where_a_thing_is_and_can_take_that_back(client, people, film, den, attic):
    client.force_login(people["sam"])
    page = client.get(reverse("item", args=[film.pk]))
    assert page.context["open_places"] and not page.context["can_edit"]
    assert _put(client, film, attic).status_code == 302
    assert _place(film) == attic
    assert client.get(reverse("item_edit", args=[film.pk])).status_code == 403
    _undo(client, film)
    assert _place(film) == den


def test_what_had_no_place_has_none_again(client, people, film, attic):
    Item.objects.filter(pk=film.pk).update(place=None)
    client.force_login(people["sam"])
    _put(client, film, attic)
    _undo(client, film)
    assert _place(film) is None


def test_a_friend_neither_sees_nor_says_it(client, people, film, den, attic):
    mine = places.from_text("My room", people["robin"])
    client.force_login(people["robin"])
    page = client.get(reverse("item", args=[film.pk]))
    assert not page.context["open_places"] and "Den" not in page.text
    assert _put(client, film, attic).status_code == 403
    assert _put(client, film, mine).status_code == 403
    Item.objects.filter(pk=film.pk).update(place=None)
    assert _put(client, film, mine).status_code == 403
    assert _place(film) is None


def test_it_stays_where_its_owner_sees_it(client, people, film, den):
    """Not in a place that is only the other's, nor in one of another family of theirs."""
    other = Group.objects.create(name="In-laws")
    other.people.create(user=people["sam"], manager=True)
    client.force_login(people["sam"])
    offered = client.get(reverse("item", args=[film.pk])).context["open_places"]
    for holder in (people["sam"], other):
        place = places.from_text("Shed", holder)
        assert place not in offered
        assert _put(client, film, place).status_code == 403
    assert _place(film) == den


def test_what_its_owner_keeps_to_themselves_stays_there(client, people, film, attic):
    secret = places.from_text("My drawer", people["alex"])
    Item.objects.filter(pk=film.pk).update(place=secret)
    client.force_login(people["sam"])
    assert not client.get(reverse("item", args=[film.pk])).context["open_places"]
    assert _put(client, film, attic).status_code == 403
    assert _place(film) == secret


def test_who_only_looks_says_nothing(client, people, film, ours, attic):
    ours.memberships.filter(group__isnull=False).update(role="viewer")
    client.force_login(people["sam"])
    assert _put(client, film, attic).status_code == 403


def test_scanning_and_filling_a_place_take_others_things_whole(client, people, film, attic, den):
    client.force_login(people["sam"])
    film.tags.create(code="BOX-7")
    client.post(reverse("place_scan", args=[attic.pk]), {"item": film.pk, "count": 1})
    assert _place(film) == attic and Item.objects.count() == 1  # not split in two
    fill = reverse("place_fill", args=[den.pk])
    assert [item.pk for item in client.get(fill, {"find": 1}).context["found"]] == [film.pk]
    client.post(f"{fill}?find=1", {"item": film.pk})
    assert _place(film) == den
    client.force_login(people["robin"])
    assert client.get(fill).status_code == 404


def test_changing_several_changes_only_where_they_are(client, people, film, attic):
    client.force_login(people["sam"])
    mine = Item.objects.create(collection=film.collection, title="Ronin", owner=people["sam"])
    send = {"items": f"{film.pk},{mine.pk}", "do": "change", "condition": "good"}
    page = client.post(reverse("several_change"), send | {"do": ""})
    assert "You can say where 1 of those is now" in page.text
    answer = client.post(reverse("several_change"), send | {"place": attic.pk}, follow=True)
    assert "2 things changed. 1 is someone else&#x27;s, so only its place changed." in answer.text
    film.refresh_from_db()
    assert (film.place, film.condition) == (attic, "") and _place(mine) == attic
    drawer = places.from_text("My drawer", people["sam"])
    answer = client.post(reverse("several_change"), {**send, "condition": "", "place": drawer.pk}, follow=True)
    assert "only go in one of your family" in answer.text
    assert _place(film) == attic and _place(mine) == drawer


def test_a_collection_that_is_not_for_lending(client, people, film, ours):
    page = reverse("item", args=[film.pk])
    client.force_login(people["robin"])
    assert "Ask to borrow it" in client.get(page).text
    client.post(reverse("item_ask", args=[film.pk]))

    client.force_login(people["alex"])
    settings = reverse("collection_settings", args=[ours.pk])
    form = {"name": "Films", "wall": ours.wall, "joint": "on", "not_for_lending": "on"}
    assert client.post(settings, form).status_code == 302
    ours.refresh_from_db()
    assert ours.not_for_lending
    assert "Lend it to someone" in client.get(page).text  # that is still for its owner to decide
    assert BorrowRequest.objects.count() == 1 and "Robin" in client.get(reverse("loans")).text

    client.force_login(people["sam"])
    assert "Ask to borrow it" not in client.get(page).text
    assert client.post(reverse("item_ask", args=[film.pk])).status_code == 403
    client.force_login(people["robin"])  # who asked before, and can still take it back
    assert "There is no answer yet" in client.get(page).text
    client.post(reverse("item_ask", args=[film.pk]), {"drop": 1})
    assert not BorrowRequest.objects.exists() and "Borrowing" not in client.get(page).text
