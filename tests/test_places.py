"""Where things are kept, and that only its holder or their family ever finds out."""

import re
from pathlib import Path

import pytest
from django.urls import reverse

from hoardstuff import siteconfig
from hoardstuff.groups.models import Group
from hoardstuff.inventory import details, labels, places
from hoardstuff.inventory.models import Collection, Item, Place

TEMPLATES = Path(__file__).resolve().parent.parent / "hoardstuff/templates"


@pytest.fixture
def den(family):
    """A shelf in the family's house."""
    return places.from_text("Willow Lane > Den > Top shelf", family)


@pytest.fixture
def kept(people, shelf, book, den, family):
    """Alex's book, in the family's house. Alex and Sam are that family. Robin is a friend who manages the same
    collection."""
    shelf.owner = people["alex"]
    shelf.save()
    shelf.memberships.create(user=people["robin"], role="manager")
    shelf.memberships.create(user=people["sam"], role="viewer")
    book.owner, book.place = people["alex"], den
    book.save()
    return book


def _pages(item):
    """Every page a thing shows on, and the ways to look for it."""
    collection = reverse("collection", args=[item.collection_id])
    return [
        "/", collection, f"{collection}?view=list", f"{collection}?view=covers", reverse("item", args=[item.pk]),
        f"{collection}?q=den&view=list", f"{reverse('search')}?q=willow", reverse("places"),
        reverse("item_find", args=[item.collection_id]), reverse("item_new", args=[item.collection_id]),
        reverse("item_edit", args=[item.pk]), reverse("item_history", args=[item.pk]),
    ]  # fmt: skip


def test_a_friend_never_learns_where_a_thing_is(client, people, kept, den):
    client.force_login(people["robin"])
    for page in _pages(kept):
        answer = client.get(page)
        assert answer.status_code == 200, page
        text = re.sub(r'name="csrfmiddlewaretoken" value="\w+"', "", answer.text)  # random, so it can say "Den"
        for name in ("Willow Lane", "Den", "Top shelf"):
            assert name not in text, (page, name)
    for name in ("place", "place_edit", "place_fill"):
        assert client.get(reverse(name, args=[den.pk])).status_code == 404
    assert client.post(reverse("place_delete", args=[den.pk])).status_code == 404


@pytest.mark.parametrize("query", [{"q": "willow"}, {"q": "hobbit shelf"}])
def test_searching_finds_a_place_only_for_who_may_know_it(client, people, kept, query):
    collection = reverse("collection", args=[kept.collection_id])
    for name, count in (("alex", 1), ("sam", 1), ("robin", 0)):
        client.force_login(people[name])
        for page in (reverse("search"), collection):
            assert client.get(page, query).context["page"].paginator.count == count, (name, page)


def test_filtering_does_not_tell_a_friend_there_is_a_place(client, people, kept, den):
    collection = reverse("collection", args=[kept.collection_id])
    client.force_login(people["robin"])
    page = client.get(collection, {"where": den.pk})
    assert page.context["page"].paginator.count == 1 and page.context["where"] == ""  # as if it wasn't asked
    mine = places.from_text("My room", people["robin"])
    Item.objects.create(collection=kept.collection, title="Dune", owner=people["robin"], place=mine)
    unplaced = client.get(collection, {"where": "none"})
    assert [item.title for item in unplaced.context["page"]] == ["The Hobbit"]  # looks like it has none

    client.force_login(people["sam"])
    house = Place.objects.get(name="Willow Lane")
    assert [i.title for i in client.get(collection, {"where": house.pk}).context["page"]] == ["The Hobbit"]


def test_the_family_sees_it_until_they_leave(client, people, kept, family):
    client.force_login(people["sam"])
    page = reverse("item", args=[kept.pk])
    assert "Top shelf" in client.get(page).text
    family.people.filter(user=people["sam"]).delete()
    assert "Top shelf" not in client.get(page).text


def test_a_public_page_never_says_where(client, people, kept, den):
    Collection.objects.update(public_token="abc")
    link = reverse("public", args=["abc"])
    for person in (None, people["alex"]):  # not even to its owner, who may be showing it to someone
        if person:
            client.force_login(person)
        for page in (f"{link}?view=list", f"{link}?where={den.pk}", reverse("public_item", args=["abc", kept.pk])):
            assert "Top shelf" not in client.get(page).text
        assert client.get(link, {"q": "willow"}).context["page"].paginator.count == 0
        assert client.get(link, {"where": "none"}).context["page"].paginator.count == 1


def test_a_friend_can_change_a_thing_without_losing_its_place(client, people, kept, den):
    client.force_login(people["robin"])
    edit = reverse("item_edit", args=[kept.pk])
    assert "place" not in client.get(edit).context["form"].fields
    mine = places.from_text("My room", people["robin"])
    form = {"title": "The Hobbit!", "copies": "1", "owner": people["alex"].pk, "place": mine.pk, "place_new": "Attic"}
    assert client.post(edit, form).status_code == 302
    kept.refresh_from_db()
    assert (kept.title, kept.place) == ("The Hobbit!", den)


def test_an_owner_who_cannot_see_the_place_keeps_it_or_replaces_it(client, people, kept, den, family):
    family.people.filter(user=people["alex"]).delete()
    client.force_login(people["alex"])
    edit, form = reverse("item_edit", args=[kept.pk]), {"title": "The Hobbit", "copies": "1", "owner": kept.owner_id}
    page = client.get(edit).text
    assert "somewhere you can" in page and "Top shelf" not in page
    client.post(edit, form | {"place": "", "place_new": ""})
    kept.refresh_from_db()
    assert kept.place == den
    client.post(edit, form | {"place": den.pk})
    kept.refresh_from_db()
    assert kept.place == den and client.post(edit, form | {"place": den.pk}).status_code == 200  # refused
    client.post(edit, form | {"place": "", "place_new": "Attic > Box 3"})
    kept.refresh_from_db()
    assert kept.place.name == "Box 3" and kept.place.parent.user == people["alex"]


def test_places_are_kept_out_of_what_exports_and_history_read(kept):
    assert "place" not in {field.path for field in details.fields_of(kept.collection)}
    assert "top shelf" not in kept.search_text
    assert "place" not in details.snapshot(kept)


def test_no_page_shows_a_things_place_without_asking_who_looks():
    for template in TEMPLATES.glob("*.html"):
        assert not re.search(r"\b(item|other|thing)\.place\b", template.read_text()), template.name


# ---- places themselves


def test_typing_a_place_makes_what_is_missing(family, people):
    shelf = places.from_text("House > Study / Shelf 2", family)
    assert [shelf.name, shelf.parent.name, shelf.parent.parent.name] == ["Shelf 2", "Study", "House"]
    assert places.from_text("house › STUDY", family) == shelf.parent
    assert places.from_text("Box", people["sam"], inside=shelf).family == family
    assert places.from_text("TV/games room", family).name == "TV/games room"
    assert places.from_text(" > ", family) is None
    for wrong in ("x" * 61, " > ".join("abcdefghijk")):
        with pytest.raises(places.BadPlace):
            places.from_text(wrong, family)


def _save(client, place, **changes):
    form = {"name": place.name, "note": "", "parent": place.parent_id or "", "holder": "me"} | changes
    answer = client.post(reverse("place_edit", args=[place.pk]), form)
    place.refresh_from_db()
    return answer


def test_a_new_place_is_the_familys_unless_said_otherwise(client, people, family):
    client.force_login(people["sam"])
    page = client.get(reverse("places"))
    assert page.context["form"].initial["holder"] == str(family.pk)
    client.post(reverse("places"), {"name": "Safe", "note": "At the bank", "parent": "", "holder": "me"})
    safe = Place.objects.get()
    assert safe.user == people["sam"]
    again = client.post(reverse("places"), {"name": "safe", "parent": "", "holder": "me"})
    assert "already" in again.text and Place.objects.count() == 1
    client.force_login(people["alex"])  # same family, and runs the server
    assert "Safe" not in client.get(reverse("places")).text
    assert client.get(reverse("place", args=[safe.pk])).status_code == 404


def test_moving_a_place_takes_what_is_inside_along(client, people, kept, den):
    client.force_login(people["sam"])
    room = den.parent
    cabin = places.from_text("Cabin", people["sam"])
    assert _save(client, room, parent=cabin.pk).status_code == 200  # Sam doesn't manage the family
    assert room.parent.name == "Willow Lane"
    client.force_login(people["alex"])
    assert _save(client, room, parent=cabin.pk).status_code == 200  # which Alex can't see
    assert _save(client, room, parent=den.pk).status_code == 200  # not inside itself
    _save(client, room, parent="", holder="me")
    den.refresh_from_db()
    assert (room.parent, room.user, den.user, den.family) == (None, people["alex"], people["alex"], None)
    client.force_login(people["sam"])
    assert "Top shelf" not in client.get(reverse("item", args=[kept.pk])).text


def test_deleting_a_place_leaves_its_things_in_the_one_around_it(client, people, kept, den):
    room = den.parent
    client.force_login(people["sam"])
    assert client.post(reverse("place_delete", args=[den.pk])).status_code == 403  # not empty, and Alex manages
    client.force_login(people["alex"])
    client.post(reverse("place_delete", args=[den.pk]))
    kept.refresh_from_db()
    assert kept.place == room
    client.post(reverse("place_delete", args=[room.parent_id]))
    room.refresh_from_db()
    assert room.parent is None
    client.post(reverse("place_delete", args=[room.pk]))
    kept.refresh_from_db()
    assert kept.place is None and not Place.objects.exists()


def test_a_family_that_ends_leaves_its_places_with_whoever_ended_it(client, people, kept, den, family):
    client.force_login(people["alex"])
    form = {"name": "The family", "kind": "friends"}
    assert client.post(reverse("group", args=[family.pk]), form).status_code == 200  # friends don't have places
    assert Group.objects.get().is_family
    client.post(reverse("group_delete", args=[family.pk]))
    assert set(Place.objects.values_list("user", flat=True)) == {people["alex"].pk}
    assert "Top shelf" in client.get(reverse("item", args=[kept.pk])).text


# ---- putting things in them


def test_putting_many_things_in_a_place_at_once(client, people, kept, den, family):
    alex = people["alex"]
    films = Collection.objects.create(owner=alex, name="Films", type=kept.collection.type)
    first, second = (Item.objects.create(collection=films, title=title) for title in ("Alien", "Heat"))
    Item.objects.create(collection=kept.collection, title="Dune", owner=people["robin"])
    client.force_login(people["sam"])
    fill = reverse("place_fill", args=[den.pk])
    assert client.get(fill).context["total"] == 0  # Sam may only look

    client.force_login(alex)
    assert client.get(fill, {"find": "1", "in": films.pk}).context["total"] == 2
    client.post(f"{fill}?find=1&q=alien", {"item": [first.pk, second.pk]})  # Heat isn't in that search
    first.refresh_from_db(), second.refresh_from_db()
    assert (first.place, second.place) == (den, None)
    attic = places.from_text("Attic", family)
    fill = reverse("place_fill", args=[attic.pk])
    assert client.get(fill).context["total"] == 2  # what has no place yet: Heat and Dune
    client.post(f"{fill}?find=1&in={films.pk}", {"all": "2"})
    assert set(films.items.values_list("place", flat=True)) == {attic.pk}
    page = client.get(reverse("place", args=[attic.pk]))
    assert page.context["place"].total == 2 and "Alien" in page.text


def test_a_place_does_not_uncover_things_in_collections_one_cannot_see(client, people, kept, den):
    kept.collection.memberships.all().delete()
    client.force_login(people["sam"])
    for page in (reverse("place", args=[den.pk]), reverse("places")):
        answer = client.get(page).text
        assert "Hobbit" not in answer and "1 thing" not in answer


def test_a_pile_is_added_to_one_place(client, people, shelf):
    client.force_login(people["robin"])
    study = places.from_text("Study", people["robin"])
    client.get(reverse("item_find", args=[shelf.pk]), {"where": study.pk})
    new = reverse("item_new", args=[shelf.pk])
    assert client.get(new).context["form"].initial["place"] == study.pk
    client.post(
        new, {"save": "1", "another": "1", "title": "Dune", "copies": "1", "place": study.pk, "place_new": "Box"}
    )
    assert Item.objects.get().place.parent == study
    assert client.get(new).context["form"].initial["place"] == Item.objects.get().place_id


# ---- labels


def _at(place):
    return reverse("at", args=[place.code])


def test_a_label_opens_the_place_only_for_who_may_see_it(client, people, den):
    away = client.get(_at(den))
    assert away.status_code == 302 and away["Location"] == f"{reverse('login')}?next={_at(den)}"
    assert "Top shelf" not in client.get(away["Location"]).text

    client.force_login(people["sam"])
    assert client.get(_at(den))["Location"] == reverse("place", args=[den.pk])
    assert client.get(_at(den).lower())["Location"] == reverse("place", args=[den.pk])

    client.force_login(people["robin"])
    answers = [client.get(at, follow=True).text for at in (_at(den), reverse("at", args=["22222222"]))]
    answers = [answer[answer.index("<main") :] for answer in answers]  # without the token to sign out with
    assert "Top shelf" not in answers[0] and "Nothing you can see has the code" in answers[0]
    assert answers[0].replace(den.code, "22222222") == answers[1]


def test_the_scan_page_reads_labels_of_any_address(client, people, den, book):
    client.force_login(people["sam"])
    for site in ("http://192.168.1.5:8000", "https://old.example.org"):
        answer = client.get(reverse("scan"), {"q": f"{site}{_at(den)}"}, follow=True)
        assert answer.redirect_chain[-1][0] == reverse("place", args=[den.pk])
    client.force_login(people["robin"])
    page = client.get(reverse("scan"), {"q": f"https://old.example.org{_at(den)}"}, follow=True).text
    assert "Nothing you can see has the code" in page and "Top shelf" not in page
    assert "data-labels" in client.get(reverse("scan")).text
    assert "data-labels" not in client.get(reverse("item_find", args=[book.collection_id])).text


def test_labels_are_for_places_one_can_see(client, people, den):
    secret = places.from_text("Robin's attic", people["robin"])
    client.force_login(people["sam"])
    page = client.get(reverse("labels"), {"place": [den.pk, secret.pk], "size": "l7160"})
    assert page.context["printed"] == 1 and "attic" not in page.text
    client.force_login(people["robin"])
    page = client.get(reverse("labels"), {"place": den.pk, "size": "l7160"})
    assert page.context["printed"] == 0 and "Top shelf" not in page.text


def test_a_label_says_the_name_and_what_it_is_inside_only_if_asked(client, people, den):
    den.note = "The key is under the mat"
    den.save()
    client.force_login(people["alex"])
    page = client.get(reverse("labels"), {"place": den.pk, "size": "cut"}).text
    sheet = page[page.index('class="sheet ') :]
    assert "Top shelf" in sheet and "Willow Lane" not in sheet and "mat" not in page
    page = client.get(reverse("labels"), {"place": den.pk, "size": "cut", "around": 1}).text
    assert "Willow Lane › Den" in page[page.index('class="sheet ') :]


def test_labels_fill_sheets_after_the_stickers_already_used(client, people, den):
    client.force_login(people["alex"])
    house = Place.objects.get(name="Willow Lane")
    asked = {"place": house.pk, "inside": 1, "copies": 7, "used": 3, "size": "l7160"}
    sheets = client.get(reverse("labels"), asked).context["sheets"]
    assert [len(sheet) for sheet in sheets] == [21, 3] and sheets[0][:3] == [None] * 3
    assert sheets[0][3].code == house.code
    odd = client.get(reverse("labels"), {"place": "x", "copies": "²", "used": "-1", "size": "?"})
    assert odd.status_code == 200 and odd.context["copies"] == 1 and not odd.context["sheets"]


def test_only_so_many_labels_at_once(client, people, monkeypatch, den):
    monkeypatch.setattr(labels, "MOST", 4)
    client.force_login(people["alex"])
    house = Place.objects.get(name="Willow Lane")
    page = client.get(reverse("labels"), {"place": house.pk, "inside": 1, "copies": 2, "size": "cut"})
    assert (page.context["printed"], page.context["total"]) == (4, 6)
    assert "out of 6" in page.text


def test_a_label_leads_to_the_address_people_open(client, people, monkeypatch, den):
    said = []
    monkeypatch.setattr(labels, "_picture", said.append)
    client.force_login(people["alex"])
    asked = {"place": den.pk, "size": "cut"}
    client.get(reverse("labels"), asked, headers={"host": "testserver"})
    page = client.get(reverse("labels"), asked, headers={"host": "localhost:8000"})
    assert "Only this computer" in page.text
    siteconfig.save("url", "https://hoard.example.org/")
    page = client.get(reverse("labels"), asked)
    assert said == [
        f"{site}{_at(den)}" for site in ("http://testserver", "http://localhost:8000", "https://hoard.example.org")
    ]
    assert "Only this computer" not in page.text


def test_adding_a_place_inside_another(client, people, family, den):
    """From the page of a place, already filled in. It is the family's, as the one around it."""
    client.force_login(people["sam"])
    room = den.parent
    address = f"{reverse('place_new')}?in={room.pk}"
    assert f'href="{address}"' in client.get(reverse("place", args=[room.pk])).text
    page = client.get(address)
    assert page.context["form"]["parent"].value() == room.pk and "Add a place in Den" in page.text
    answer = client.post(address, {"name": "Bottom shelf", "parent": room.pk, "holder": "me"})
    assert answer.url == reverse("place", args=[room.pk])
    made = Place.objects.get(name="Bottom shelf")
    assert (made.parent, made.family, made.user) == (room, family, None)
    again = client.post(address, {"name": "bottom shelf", "parent": room.pk, "holder": "me"})
    assert "There is already a bottom shelf there." in again.text
    # It can also stand on its own after all.
    assert client.post(address, {"name": "Garage", "parent": "", "holder": "me"}).url == reverse("places")
    assert Place.objects.get(name="Garage").user == people["sam"]


def test_a_place_someone_cannot_see_is_not_named(robin, den):
    page = robin.get(f"{reverse('place_new')}?in={den.pk}")
    assert page.context["around"] is None and "Top shelf" not in page.text
    robin.post(f"{reverse('place_new')}?in={den.pk}", {"name": "Mine", "parent": den.pk, "holder": "me"})
    assert not Place.objects.filter(name="Mine").exists()
