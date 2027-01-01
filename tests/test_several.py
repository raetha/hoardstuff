"""Changing several things at once, and that nobody gets to change more this way than on a thing's own page."""

from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from hoardstuff.inventory import several
from hoardstuff.inventory.models import Collection, CollectionType, Item, Place
from hoardstuff.lists.keeping import put
from hoardstuff.lists.models import ThingList
from hoardstuff.tracking.models import Personal

CHANGE = "/several/change/"


@pytest.fixture
def shared(shelf, people):
    """Robin's books, where Sam adds things and Alex only looks: two of Robin's, one of Sam's."""
    shelf.memberships.create(user=people["sam"], role="member")
    shelf.memberships.create(user=people["alex"], role="viewer")
    add = Item.objects.create
    made = {
        "dune": add(collection=shelf, title="Dune", maker="Frank Herbert", data={"format": "Paperback"}),
        "emma": add(collection=shelf, title="Emma", maker="Jane Austen", data={"subjects": ["Romance"]}),
        "ubik": add(collection=shelf, title="Ubik", maker="Philip K. Dick", owner=people["sam"]),
    }
    for item in made.values():
        item.refresh_from_db()
    return made


def _send(client, items, do="change", **values):
    ticked = ",".join(str(item.pk) for item in items)
    return client.post(CHANGE, {"items": ticked, "do": do, "asked": "", **values}, follow=True)


def _says(answer) -> str:
    return " ".join(str(message) for message in answer.context["messages"])


def _fresh(item) -> Item:
    return Item.everything.get(pk=item.pk)


# ---- ticking


def test_a_collection_leads_to_its_things(client, people, shared, shelf):
    client.force_login(people["robin"])
    page = client.get(reverse("collection", args=[shelf.pk]), {"only": "Paperback", "q": "dune"})
    answer = client.get(f"/several/?{page.context['several']}")
    assert [item.title for item in answer.context["items"]] == ["Dune"]
    assert reverse("several") in client.get("/search/").text
    everything = client.get("/several/", {"in": shelf.pk})
    assert len(everything.context["items"]) == 3 and everything.context["back"] == f"/collections/{shelf.pk}/"


def test_the_ticked_ones_or_all_of_them(client, people, shared, shelf):
    client.force_login(people["robin"])
    asked = {"asked": f"in={shelf.pk}"}
    some = client.post(CHANGE, {**asked, "item": [shared["dune"].pk, shared["emma"].pk]})
    assert [thing.title for thing in some.context["things"]] == ["Dune", "Emma"]
    assert client.post(CHANGE, {**asked, "all": "1"}).context["total"] == 3
    none = client.post(CHANGE, asked, follow=True)
    assert "Tick what to change." in _says(none) and none.redirect_chain[0][0] == f"/several/?in={shelf.pk}"
    assert client.get(CHANGE).status_code == 405


def test_too_many_are_refused(client, people, shared, shelf, monkeypatch):
    monkeypatch.setattr(several, "MOST", 2)
    client.force_login(people["robin"])
    assert "Change all" not in client.get("/several/", {"in": shelf.pk}).text
    answer = client.post(CHANGE, {"asked": f"in={shelf.pk}", "all": "1"}, follow=True)
    assert "more than 2 things" in _says(answer)


def test_what_someone_cannot_see_is_not_there(client, people, book):
    client.force_login(people["sam"])
    answer = _send(client, [book], maker="Me")
    assert "Tick what to change." in _says(answer) and _fresh(book).maker == "J. R. R. Tolkien"
    assert "Hobbit" not in client.get("/several/").text


# ---- details


def test_changing_details_leaves_the_rest_and_keeps_a_history(client, people, shared):
    client.force_login(people["robin"])
    things = [shared["dune"], shared["emma"]]
    answer = _send(client, things, data_format="Hardcover", condition="good", price="9.50", value="12")
    assert "2 things changed." in _says(answer)
    for thing in map(_fresh, things):
        assert thing.data["format"] == "Hardcover" and thing.condition == "good"
        assert thing.price == Decimal("9.50") and thing.valued_on == timezone.localdate()
        assert "data.format" in thing.edited and thing.changes.get().by == people["robin"]
        assert set(thing.changes.get().values) == {"data.format", "condition", "price", "value", "valued_on"}
    assert _fresh(shared["dune"]).maker == "Frank Herbert"
    again = _send(client, things, data_format="Hardcover")
    assert "Nothing changed. 2 were like that already." in _says(again)
    assert _fresh(shared["dune"]).changes.count() == 1


def test_a_list_gets_more_or_less_or_something_else(client, people, shared):
    client.force_login(people["robin"])
    things = [shared["dune"], shared["emma"]]

    def subjects():
        return [_fresh(thing).data.get("subjects") for thing in things]

    _send(client, things, data_subjects="Classic, romance", **{"how-data_subjects": "add"})
    assert subjects() == [["Classic", "romance"], ["Romance", "Classic"]]
    _send(client, things, data_subjects="Romance", **{"how-data_subjects": "out"})
    assert subjects() == [["Classic"], ["Classic"]]
    _send(client, things, data_subjects="Fiction", **{"how-data_subjects": "set"})
    assert subjects() == [["Fiction"], ["Fiction"]]
    _send(client, things, **{"empty-data_subjects": "on"})
    assert subjects() == [None, None]


def test_notes_are_added_once_and_emptying(client, people, shared):
    dune = shared["dune"]
    Item.objects.filter(pk=dune.pk).update(notes="Loose page", store="Corner shop", signed=True, signed_by="Frank")
    client.force_login(people["robin"])
    for _ in range(2):
        _send(client, [dune], notes="From the attic")
    assert _fresh(dune).notes == "Loose page\nFrom the attic"
    _send(client, [dune], signed="no", **{"empty-store": "on"})
    fresh = _fresh(dune)
    assert (fresh.store, fresh.signed, fresh.signed_by) == ("", False, "")
    _send(client, [dune], store="Here")
    answer = _send(client, [dune], store="There", **{"empty-store": "on"})
    assert "not both" in answer.text and _fresh(dune).store == "Here"


def test_values_that_cannot_be_are_said_and_nothing_changes(client, people, shared):
    client.force_login(people["robin"])
    for wrong in ({"year": "soon"}, {"price": "-1"}, {"data_format": "Scroll"}, {"copies": "0"}, {"owner": "99999999"}):
        answer = _send(client, [shared["dune"]], condition="good", **wrong)
        assert answer.context["form"].errors, wrong
        assert _fresh(shared["dune"]).condition == ""
    assert "Fill in what to change." in _says(_send(client, [shared["dune"]]))


def test_only_what_all_types_have_is_offered(client, people, shared):
    kind = CollectionType.objects.get(lookup="screen")
    films = Collection.objects.create(owner=people["robin"], name="Films", type=kind)
    film = Item.objects.create(collection=films, title="Alien", maker="Ridley Scott")
    client.force_login(people["robin"])
    answer = client.post(CHANGE, {"item": [film.pk, shared["dune"].pk]})
    form = answer.context["form"]
    assert "condition" in form.fields and "data_pages" not in form.fields and form.fields["maker"].label == "Made by"
    assert not answer.context["targets"] and "status" not in form.fields
    _send(client, [film, shared["dune"]], acquired_on="2026-12-01")
    assert _fresh(film).acquired_on == _fresh(shared["dune"]).acquired_on == date(2026, 12, 1)


# ---- who may


def test_a_member_changes_only_their_own(client, people, shared):
    client.force_login(people["sam"])
    everything = list(shared.values())
    answer = _send(client, everything, condition="worn", notes="Mine")
    assert "1 thing changed. 2 are someone else's" in _says(answer)
    assert [_fresh(thing).condition for thing in everything] == ["", "", "worn"]
    _send(client, everything, do="remove", why="bin")
    assert [bool(_fresh(thing).binned_at) for thing in everything] == [False, False, True]


def test_someone_who_only_looks_changes_nothing_but_their_lists(client, people, shared):
    Item.objects.filter(pk=shared["dune"].pk).update(store="A secret shop", price=77)
    client.force_login(people["alex"])
    everything = list(shared.values())
    page = client.post(CHANGE, {"item": [thing.pk for thing in everything]})
    assert "secret shop" not in page.text and "77" not in page.context["form"].as_p()
    assert "condition" not in page.context["form"].fields and "Remove them" not in page.text
    for do, values in (
        ("change", {"condition": "worn", "place": "-", "owner": people["alex"].pk}),
        ("remove", {"why": "sold"}),
        ("move", {"to": shared["dune"].collection_id}),
    ):
        _send(client, everything, do=do, **values)
        for thing in everything:
            fresh = _fresh(thing)
            assert (fresh.condition, fresh.gone, fresh.changed_at) == ("", "", thing.changed_at), do
    _send(client, everything, list_in="To borrow", status="wanted")
    assert ThingList.objects.get(owner=people["alex"], name="To borrow").entries.count() == 3
    assert Personal.objects.filter(user=people["alex"], status="wanted").count() == 3
    _send(client, everything[:2], list_out=ThingList.objects.get(name="To borrow").pk, status="-")
    assert ThingList.objects.get(name="To borrow").entries.count() == 1
    assert Personal.objects.filter(user=people["alex"], status="wanted").count() == 1


def test_a_list_of_someone_else_takes_things_and_gives_back_only_those(client, people, shared):
    watch = ThingList.objects.create(owner=people["robin"], name="To read")
    watch.memberships.create(user=people["sam"], adds=True)
    put(watch, [shared["dune"].pk])
    client.force_login(people["sam"])
    things = list(shared.values())
    page = _send(client, things, list_in="To read (from Robin)")
    assert "2 things added to To read." in _says(page)
    assert watch.entries.filter(added_by=people["sam"]).count() == 2
    _send(client, things, list_out=watch.pk)
    assert [entry.item for entry in watch.entries.all()] == [shared["dune"]]
    _send(client, things, list_in="To read")  # without the label it is a new one of their own
    assert ThingList.objects.get(owner=people["sam"]).entries.count() == 3 and watch.entries.count() == 1


def test_what_a_member_may_not_know_is_not_summed_up(client, people, shared):
    Item.objects.filter(pk=shared["dune"].pk).update(store="A secret shop")
    client.force_login(people["sam"])
    assert "secret shop" not in client.post(CHANGE, {"item": [thing.pk for thing in shared.values()]}).text


def test_giving_things_to_someone(client, people, shared):
    client.force_login(people["robin"])
    _send(client, [shared["dune"], shared["ubik"]], owner=people["sam"].pk)
    assert _fresh(shared["dune"]).owner == _fresh(shared["ubik"]).owner == people["sam"]
    client.force_login(people["sam"])  # who can give theirs to nobody
    answer = _send(client, [shared["ubik"]], owner=people["robin"].pk)
    assert _fresh(shared["ubik"]).owner == people["sam"] and "owner" not in answer.context["form"].fields


def test_only_owners_move_things(client, people, shared):
    mine = Collection.objects.create(owner=people["robin"], name="Attic", type=shared["dune"].collection.type)
    sams = Collection.objects.create(owner=people["sam"], name="Sam's", type=mine.type)
    client.force_login(people["robin"])
    answer = _send(client, list(shared.values()), do="move", to=mine.pk)
    assert "2 things are in Attic now. 1 is someone else's" in _says(answer)
    assert [_fresh(thing).collection for thing in shared.values()] == [mine, mine, shared["ubik"].collection]
    assert _fresh(shared["dune"]).owner == people["robin"]
    assert "Choose where" in _says(_send(client, [shared["dune"]], do="move", to=sams.pk))
    assert _fresh(shared["dune"]).collection == mine


def test_a_place_of_someone_else_stays(client, people, family, shared):
    """Robin's friend Alex keeps one at home, which Robin can change but not see."""
    home = Place.objects.create(name="Willow Lane", family=family)
    ubik = shared["ubik"]
    Item.objects.filter(pk=ubik.pk).update(place=home)
    client.force_login(people["robin"])
    answer = _send(client, [shared["dune"], ubik], place_new="Study > Shelf 2")
    assert "1 thing changed. 1 is somewhere you can't see" in _says(answer) and "Willow" not in answer.text
    assert _fresh(ubik).place == home and _fresh(shared["dune"]).place.name == "Shelf 2"
    _send(client, [shared["dune"]], place="-")
    assert _fresh(shared["dune"]).place is None
    _send(client, [shared["dune"]], place=home.pk)  # it isn't among the choices
    assert _fresh(shared["dune"]).place is None


# ---- box sets


@pytest.fixture
def boxed(shelf, people):
    box = Item.objects.create(collection=shelf, title="The Lord of the Rings")
    inside = [Item.objects.create(collection=shelf, box=box, title=title) for title in ("Fellowship", "Towers")]
    return [*inside, box]


def test_what_is_in_a_box_follows_it(client, people, shelf, boxed):
    shelf.memberships.create(user=people["sam"], role="member")
    client.force_login(people["robin"])
    answer = _send(client, boxed, condition="good", place_new="Hall", owner=people["sam"].pk)
    assert "3 things changed." in _says(answer) and "box set" not in _says(answer)
    for thing in map(_fresh, boxed):
        assert (thing.condition, thing.place.name, thing.owner) == ("good", "Hall", people["sam"])
    answer = _send(client, boxed[:1], place="-", condition="worn")
    assert "1 thing changed. 1 is in a box set" in _says(answer)
    assert _fresh(boxed[0]).place.name == "Hall" and _fresh(boxed[0]).condition == "worn"


def test_a_box_goes_to_the_bin_and_comes_back_whole(client, people, boxed, book):
    client.force_login(people["robin"])
    answer = _send(client, [*boxed, book], do="remove", why="bin")
    assert "2 things are in the bin for 30 days." in _says(answer)
    assert all(_fresh(thing).binned_at for thing in boxed)
    page = client.get(reverse("bin"))
    assert len(page.context["page"]) == 2
    client.force_login(people["sam"])
    client.post("/removed/put-back/", {"item": [boxed[2].pk, book.pk]})
    assert _fresh(book).binned_at
    client.force_login(people["robin"])
    answer = client.post("/removed/put-back/", {"item": [boxed[2].pk, book.pk]}, follow=True)
    assert "2 things put back." in _says(answer)
    assert Item.objects.filter(pk__in=[thing.pk for thing in boxed], box=boxed[2]).count() == 2


def test_sold_things_come_back_too(client, people, shared):
    client.force_login(people["robin"])
    things = [shared["dune"], shared["emma"]]
    answer = _send(client, things, do="remove", why="sold", on="2026-12-20", to="The fair")
    assert "2 things are marked as sold." in _says(answer)
    assert (_fresh(things[0]).gone, _fresh(things[0]).gone_to) == ("sold", "The fair")
    assert "not both" not in answer.text
    client.post("/removed/put-back/", {"item": [t.pk for t in things], "let_go": "1"})
    assert Item.objects.filter(pk__in=[t.pk for t in things]).count() == 2
    refused = _send(client, things, do="remove", why="bin", to="Someone")
    assert "Say whether you sold them" in refused.text and Item.objects.filter(pk=things[0].pk).exists()


def test_moving_a_box_takes_what_is_in_it(client, people, shelf, boxed):
    attic = Collection.objects.create(owner=people["robin"], name="Attic", type=shelf.type)
    client.force_login(people["robin"])
    assert "2 are in a box set" in _says(_send(client, [*boxed[:2], Item.objects.create(
        collection=shelf, title="Emma")], do="move", to=attic.pk))  # fmt: skip
    assert "1 thing is in Attic now." in _says(_send(client, boxed, do="move", to=attic.pk))
    assert {_fresh(thing).collection for thing in boxed} == {attic}


def test_many_things_take_few_queries(people, shelf, django_assert_max_num_queries):
    things = Item.objects.bulk_create([Item(collection=shelf, title=f"Book {n}", sort_title=n) for n in range(60)])
    field = next(field for field in several.alike([shelf]) if field.path == "data.format")
    changes = several.Changes([several.New(field, "Paperback")])
    with django_assert_max_num_queries(60 * 4 + 30):
        assert several.change(people["robin"], [thing.pk for thing in things], changes).changed == 60
