"""Undoing what was done to places: adding, changing and deleting them, and the codes on them."""

import pytest
from django.urls import reverse

from hoardstuff.inventory import places
from hoardstuff.inventory.models import Action, Item, Place

from .test_undo import fresh, says, undo

pytestmark = pytest.mark.django_db


@pytest.fixture
def house(people):
    return places.from_text("House", people["robin"])


@pytest.fixture
def den(house, people):
    return places.from_text("Den", None, inside=house)


def delete(client, place):
    page = client.post(reverse("place_delete", args=[place.pk]), follow=True)
    assert "deleted." in says(page) and "undo" in page.text
    return page


def save(client, place, **values):
    form = client.get(reverse("place_edit", args=[place.pk])).context["form"]
    sent = {name: form[name].value() or "" for name in form.fields} | values
    page = client.post(reverse("place_edit", args=[place.pk]), sent, follow=True)
    assert "Saved." in says(page)


def put(thing, place):
    Item._base_manager.filter(pk=thing.pk).update(place=place)


def test_a_deleted_place_comes_back_with_all_that_was_in_it(robin, shelf, people, house, den, book):
    box = shelf.items.create(title="Box", place=den)
    inside = shelf.items.create(title="Emma", place=den, box=box)
    shelf_in_it = places.from_text("Shelf", None, inside=den)
    Place.objects.filter(pk=den.pk).update(note="Behind the door")
    den.tags.create(code="0042")
    put(book, den)
    delete(robin, den)
    assert fresh(book).place == house and Place.objects.get(name="Shelf").parent == house

    change = robin.get(reverse("change", args=[Action.objects.first().pk]))
    assert "House › Den" in change.text and "3 things were in it" in change.text
    assert "House › Den" in robin.get(reverse("changes")).text

    assert "Undone." in says(undo(robin))
    back = Place.objects.get(pk=den.pk)
    assert (back.parent, back.note, back.code) == (house, "Behind the door", den.code)
    assert [tag.code for tag in back.tags.all()] == ["0042"]
    assert {fresh(one).place_id for one in (book, box, inside)} == {den.pk}
    assert Place.objects.get(pk=shelf_in_it.pk).parent == back

    undo(robin)  # which is the redo
    assert not Place.objects.filter(pk=den.pk).exists() and fresh(inside).place == house
    undo(robin)
    assert fresh(inside).place_id == den.pk


def test_what_was_put_elsewhere_since_stays_there(robin, shelf, people, house, den, book):
    other = shelf.items.create(title="Emma", place=den)
    put(book, den)
    delete(robin, den)
    put(book, places.from_text("Attic", people["robin"]))
    assert "1 was changed again since" in says(undo(robin))
    assert fresh(book).place.name == "Attic" and fresh(other).place_id == den.pk


def test_what_is_in_a_box_stays_where_its_box_is(robin, shelf, people, house, den, book):
    """It was put in a box since, or the other way round."""
    attic = places.from_text("Attic", people["robin"])
    box, elsewhere = shelf.items.create(title="Box", place=den), shelf.items.create(title="Chest", place=house)
    loose = shelf.items.create(title="Emma", place=attic)
    put(book, den)
    delete(robin, den)
    Item.objects.filter(pk=book.pk).update(box=elsewhere, place=house)
    Item.objects.filter(pk=loose.pk).update(box=box, place=house)
    undo(robin)
    assert fresh(box).place_id == den.pk == fresh(loose).place_id
    assert fresh(book).place_id == house.pk


def test_places_that_were_deleted_one_by_one_come_back_from_the_last_to_the_first(robin, house, den, book):
    put(book, den)
    delete(robin, den)
    first = Action.objects.first()
    delete(robin, house)
    second = Action.objects.first()
    assert fresh(book).place is None
    undo(robin, second)
    undo(robin, first)
    assert fresh(book).place.parent == house


def test_a_place_comes_back_on_its_own_when_the_one_around_it_is_gone(robin, house, den):
    delete(robin, den)
    first = Action.objects.first()
    delete(robin, house)
    undo(robin, first)
    assert Place.objects.get(pk=den.pk).parent is None


def test_a_place_cant_come_back_beside_another_of_its_name(robin, house, den):
    delete(robin, den)
    places.from_text("den", None, inside=house)
    page = undo(robin, Action.objects.first())
    assert "another one there has its name" in says(page) and "Nothing changed" in says(page)
    assert Place.objects.filter(name__iexact="den").count() == 1


def test_a_new_place_goes_unless_something_is_in_it(robin, people, book):
    form = {"name": "Attic", "note": "", "parent": "", "holder": "me"}
    assert "undo" in robin.post(reverse("places"), form, follow=True).text
    added = Action.objects.first()
    attic = Place.objects.get()
    put(book, attic)
    assert "there is something in it now" in says(undo(robin, added))
    put(book, None)
    page = robin.post(
        reverse("undo", args=[added.pk]), follow=True,
        headers={"referer": f"http://testserver{reverse('place', args=[attic.pk])}"},
    )  # fmt: skip
    assert page.status_code == 200 and not Place.objects.exists()
    undo(robin)
    assert Place.objects.get().pk == attic.pk


def test_a_changed_place_is_as_it_was(robin, people, house, den):
    attic = places.from_text("Attic", people["robin"])
    save(robin, den, name="Study", note="Upstairs", parent=attic.pk)
    renamed = Action.objects.first()
    assert "Attic › Study" in robin.get(reverse("change", args=[renamed.pk])).text
    undo(robin)
    den.refresh_from_db()
    assert (den.name, den.note, den.parent) == ("Den", "", house)
    undo(robin)
    save(robin, den, name="Library")
    assert "changed again since" in says(undo(robin, renamed))
    den.refresh_from_db()
    assert (den.name, den.note, den.parent) == ("Library", "", house)


def test_a_code_goes_back_and_forth_between_a_place_and_a_thing(robin, den, book):
    page, thing = reverse("place_tags", args=[den.pk]), reverse("item_tags", args=[book.pk])

    def where():
        return [list(one.tags.values_list("code", flat=True)) for one in (den, book)]

    robin.post(page, {"code": "0042"})
    robin.post(thing, {"code": "0042", "instead": "1", "which": "all"})
    assert where() == [[], ["0042"]]
    assert "Undone." in says(undo(robin))
    assert where() == [["0042"], []]
    undo(robin)
    assert where() == [[], ["0042"]]
    robin.post(page, {"code": "0042", "instead": "1"})
    assert where() == [["0042"], []]
    undo(robin)
    assert where() == [[], ["0042"]]
    undo(robin)
    robin.post(page, {"remove": den.tags.get().pk})
    assert where() == [[], []]
    undo(robin)
    assert where() == [["0042"], []]


def test_only_who_did_it_sees_it_and_only_while_they_may(client, people, family, shelf, book):
    den = places.from_text("Den", family)
    put(book, den)
    client.force_login(people["alex"])
    delete(client, den)
    action = Action.objects.first()
    client.force_login(people["sam"])
    assert "Den" not in client.get(reverse("changes")).text
    assert client.get(reverse("change", args=[action.pk])).status_code == 404
    assert client.post(reverse("undo", args=[action.pk])).status_code == 404

    family.people.filter(user=people["alex"]).update(manager=False)
    client.force_login(people["alex"])
    assert "isn't yours to change" in says(undo(client, action))
    family.people.filter(user=people["alex"]).delete()
    assert "Den" not in client.get(reverse("change", args=[action.pk])).text
    assert "isn't yours to change" in says(undo(client, action))
    family.people.create(user=people["alex"], manager=True)
    assert "Undone." in says(undo(client, action))
    assert fresh(book).place_id == den.pk and Place.objects.get().family == family


def test_a_copy_that_waits_to_be_set_apart_keeps_its_place(robin, people, house, den, shelf, book):
    put(book, den)
    other = shelf.items.create(title=book.title, maker=book.maker, place=den)
    robin.post(reverse("item_join", args=[book.pk]), {"other": other.pk})
    joined = Action.objects.first()
    delete(robin, den)
    assert Item.joined.get().place == house
    undo(robin)
    undo(robin, joined)
    assert fresh(other).place_id == fresh(book).place_id == den.pk
