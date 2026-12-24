"""Box sets, and the seasons of a series."""

import json
from decimal import Decimal

import pytest
from django.urls import reverse

from hoardstuff import lookup, siteconfig
from hoardstuff.exporting.gather import Export
from hoardstuff.importing.filling import fill
from hoardstuff.importing.models import Unfilled
from hoardstuff.importing.saving import bring_in
from hoardstuff.inventory import boxes, copies, removing, seasons
from hoardstuff.inventory.models import Collection, CollectionType, Item, Place
from hoardstuff.inventory.refresh import refresh
from hoardstuff.lending import loans as lending
from hoardstuff.lending.models import Loan
from hoardstuff.lists.keeping import Lists, put
from hoardstuff.plugins import Record
from hoardstuff.plugins.included.hoardstuff import record_of
from hoardstuff.tracking.models import Personal
from hoardstuff.wishes.keeping import into
from hoardstuff.wishes.models import WishList

SHOW = {
    "id": 1438, "name": "The Wire", "first_air_date": "2002-06-02", "overview": "Baltimore.",
    "poster_path": "/wire.jpg", "created_by": [{"name": "David Simon"}], "genres": [{"name": "Crime"}],
    "seasons": [
        {"season_number": 0, "air_date": "2006-12-01", "poster_path": None},
        {"season_number": 1, "air_date": "2002-06-02", "poster_path": "/one.jpg"},
        {"season_number": 2, "air_date": "2003-06-01", "poster_path": "/two.jpg"},
        {"season_number": 3, "air_date": "2004-09-19", "poster_path": None},
        {"season_number": 4, "air_date": "2999-01-01", "poster_path": None},
        {"season_number": 5, "air_date": None, "poster_path": None},
    ],
}  # fmt: skip


@pytest.fixture
def films(people):
    return Collection.objects.create(owner=people["robin"], name="Films", type=CollectionType.objects.get(slug="dvds"))


@pytest.fixture
def add(films, people):
    def make(title, **more):
        return Item.objects.create(collection=films, title=title, added_by=people["robin"], **more)

    return make


@pytest.fixture
def box(add, people):
    made = add("Alien Quadrilogy", data={"format": "DVD"}, price=Decimal(40), copies=2)
    boxes.add_titles(made, "Alien (1979)\n\nAliens\naliens", by=people["robin"])
    return made


@pytest.fixture
def wire(web):
    siteconfig.save("tmdb_key", "k")
    web.answers["search/multi"] = {"results": [{**SHOW, "media_type": "tv"}]}
    web.answers["3/tv/1438"] = SHOW
    return web


def titles(items):
    return [item.title for item in items]


def test_what_is_in_a_box_goes_where_the_box_goes(box, films, people):
    alien, aliens = box.contents.order_by("pk")
    assert (alien.title, alien.year, alien.data, alien.price) == ("Alien", 1979, {"format": "DVD"}, None)
    assert aliens.copies == 2
    shared = Collection.objects.create(owner=people["robin"], name="Shared", type=films.type)
    box.collection, box.owner = shared, people["sam"]
    box.place = Place.objects.create(name="Study", user=people["robin"])
    box.save()
    for film in box.contents.all():
        assert (film.collection, film.owner, film.place) == (shared, people["sam"], box.place)
    # And stays there, whatever someone does to it alone.
    film.owner = None
    film.save()
    assert film.owner == people["sam"]


def test_the_shelf_shows_the_box_and_searching_finds_what_is_in_it(client, box, add, films, people):
    add("Heat")
    client.force_login(people["robin"])
    page = client.get(reverse("collection", args=[films.pk]))
    assert titles(page.context["page"]) == ["Alien Quadrilogy", "Heat"]
    assert "2 discs, and 2 more inside box sets" in page.text
    shelf = next(part.shelf for part in client.get(reverse("home")).context["parts"] if part.shelf)
    assert titles(shelf.shown) == ["Alien Quadrilogy", "Heat"]
    found = client.get(reverse("collection", args=[films.pk]), {"q": "aliens", "view": "covers"})
    assert titles(found.context["page"]) == ["Aliens"] and "In Alien Quadrilogy" in found.text
    everywhere = reverse("search")
    assert titles(client.get(everywhere, {"q": "aliens"}).context["page"]) == ["Aliens"]
    assert titles(client.get(everywhere, {"box": "set"}).context["page"]) == ["Alien Quadrilogy"]
    assert titles(client.get(everywhere, {"box": "in"}).context["page"]) == ["Alien", "Aliens"]
    assert "2 inside box sets" in client.get(reverse("statistics")).text


def test_pages_lead_from_the_box_to_the_film_and_back(client, box, people):
    alien = box.contents.get(title="Alien")
    Personal.objects.create(item=alien, user=people["robin"], status="read")
    client.force_login(people["robin"])
    page = client.get(reverse("item", args=[box.pk])).text
    assert "In this box" in page and alien.href in page and "Watched" in page
    page = client.get(alien.href).text
    assert box.href in page and "Take it out of the box" in page
    assert "One more just like it" not in page and "Move it" not in page
    edit = client.get(reverse("item_edit", args=[alien.pk]))
    assert not {"owner", "place", "copies"} & set(edit.context["form"].fields)
    assert client.post(reverse("item_one_more", args=[alien.pk])).status_code == 404
    client.post(reverse("item_out", args=[alien.pk]))
    alien.refresh_from_db()
    assert alien.box is None


def test_someone_who_may_only_look_cannot_change_a_box(client, box, films, people):
    films.memberships.create(user=people["sam"], role="viewer")
    alien = box.contents.first()
    client.force_login(people["sam"])
    page = client.get(box.href).text
    assert alien.href in page and "Change what is in it" not in page
    for name, pk in (("item_contents", box.pk), ("item_out", alien.pk)):
        assert client.post(reverse(name, args=[pk]), {"titles": "Heat"}).status_code == 403
    assert client.get(reverse("item_find", args=[films.pk]), {"box": box.pk}).status_code == 403


def test_putting_in_what_is_here_already(client, box, add, films, people):
    films.memberships.create(user=people["sam"], role="member")
    heat, hers, other = add("Heat"), add("Ran", owner=people["sam"]), add("Another box")
    boxes.add_titles(other, "Solaris", by=people["robin"])
    client.force_login(people["robin"])
    url = reverse("item_contents", args=[box.pk])
    assert titles(client.get(url).context["found"]) == ["Heat"]
    everything = [item.pk for item in Item.objects.all()]
    client.post(url, {"item": everything})
    assert set(titles(box.contents.all())) == {"Alien", "Aliens", "Heat"}
    for thing in (hers, other):
        thing.refresh_from_db()
        assert thing.box is None
    client.post(url, {"out": heat.pk})
    assert box.contents.count() == 2
    assert client.post(url, {"out": hers.pk}).status_code == 404
    assert client.get(reverse("item_contents", args=[box.contents.first().pk])).status_code == 404


def test_typed_titles_are_looked_up_afterwards(client, add, people, web):
    siteconfig.save("tmdb_key", "k")
    made = add("Alien Quadrilogy")
    client.force_login(people["robin"])
    client.post(reverse("item_contents", args=[made.pk]), {"titles": "Heat"})
    heat = made.contents.get()
    assert Unfilled.objects.get().item == heat
    film = {"id": 949, "title": "Heat", "release_date": "1995-12-15", "media_type": "movie"}
    web.answers |= {"search/multi": {"results": [film]}, "movie/949": film}
    fill(heat)
    heat.refresh_from_db()
    assert (heat.year, heat.source_id, heat.box) == (1995, "movie/949", made)


def test_adding_to_a_box_from_a_search(client, box, films, people, web):
    siteconfig.save("tmdb_key", "k")
    film = {"id": 949, "title": "Heat", "release_date": "1995-12-15", "media_type": "movie"}
    web.answers |= {"search/multi": {"results": [film]}, "movie/949": film}
    client.force_login(people["robin"])
    page = client.get(reverse("item_find", args=[films.pk]), {"q": "heat", "box": box.pk})
    candidate = page.context["result"].candidates[0].signed
    assert page.text.count(f'name="box" value="{box.pk}"') >= 3
    done = client.post(reverse("item_quick_add", args=[films.pk]), {"candidate": candidate, "box": box.pk})
    assert done.url.endswith(f"?box={box.pk}")
    client.post(reverse("item_new", args=[films.pk]), {"save": "1", "title": "Ran", "box": box.pk})
    assert {"Heat", "Ran"} < set(titles(box.contents.all()))
    assert box.contents.get(title="Heat").data["format"] == "DVD"
    # What is in a box can't be counted twice, and nothing goes in it.
    again = client.get(reverse("item_find", args=[films.pk]), {"q": "heat"}).context["result"].candidates[0]
    assert again.owned.title == "Heat" and not again.one_more
    inside = {"box": box.contents.first().pk}
    assert client.get(reverse("item_find", args=[films.pk]), inside).status_code == 404


def test_copies_of_a_box(client, box, films, people):
    copies.count_one_more(box)
    assert set(box.contents.values_list("copies", flat=True)) == {3}
    box.refresh_from_db()
    apart = copies.set_apart(box, by=people["robin"])
    assert sorted(titles(apart.contents.all())) == ["Alien", "Aliens"]
    assert set(box.contents.values_list("copies", flat=True)) == {2} and apart.contents.first().copies == 1
    client.force_login(people["robin"])
    data = {"save": "1", "copy_of": box.pk, "title": "Alien Quadrilogy", "copies": "1"}
    made = client.post(reverse("item_new", args=[films.pk]), data)
    assert Item.objects.get(pk=made.url.strip("/").split("/")[-1]).contents.count() == 2


def remove(client, item, why="bin", **said):
    return client.post(reverse("item_remove", args=[item.pk]), {"why": why, "count": item.copies, **said})


def test_a_box_goes_to_the_bin_and_comes_back(client, box, films, people):
    client.force_login(people["robin"])
    alien, aliens = box.contents.order_by("pk")
    remove(client, alien)
    remove(client, box)
    assert not films.items.exists()
    assert titles(client.get(reverse("bin")).context["page"]) == ["Alien Quadrilogy", "Alien"]
    client.post(reverse("item_put_back", args=[box.pk]))
    # Alien was removed before, and stays there.
    assert titles(films.items.all()) == ["Alien Quadrilogy", "Aliens"]
    box.refresh_from_db()
    box.copies = 5
    box.save()
    client.post(reverse("item_put_back", args=[alien.pk]))
    alien.refresh_from_db()
    assert (alien.box, alien.copies) == (box, 5)


def test_a_box_that_is_sold(client, box, films, people):
    client.force_login(people["robin"])
    alien, aliens = box.contents.order_by("pk")
    remove(client, alien, "sold", got="4")
    alien = Item.everything.get(pk=alien.pk)
    assert alien.box is None and alien.gone == "sold"
    remove(client, aliens)
    remove(client, box, "sold", got="30", on="2026-12-01")
    page = client.get(reverse("let_go")).context
    assert sorted(titles(page["page"])) == ["Alien", "Alien Quadrilogy"] and "34" in page["got"]
    # Its box is gone now, so it comes back by itself.
    client.post(reverse("item_put_back", args=[aliens.pk]))
    aliens.refresh_from_db()
    assert aliens.box is None and titles(films.items.all()) == ["Aliens"]
    client.post(reverse("item_put_back", args=[box.pk]))
    assert titles(films.items.all()) == ["Alien Quadrilogy", "Aliens"]


def test_selling_one_of_two_boxes(client, box, films, people):
    client.force_login(people["robin"])
    client.post(reverse("item_remove", args=[box.pk]), {"why": "sold", "count": 1})
    assert [(item.title, item.copies) for item in films.items.all()] == [
        ("Alien", 1), ("Alien Quadrilogy", 1), ("Aliens", 1),
    ]  # fmt: skip
    assert Item.everything.filter(gone="sold").count() == 3


def test_keeping_what_is_in_a_box(client, box, films, people):
    client.force_login(people["robin"])
    assert "2 things in this box" in client.get(reverse("item_remove", args=[box.pk])).text
    remove(client, box, keep="on")
    assert titles(films.items.all()) == ["Alien", "Aliens"] and not films.items.exclude(box=None).exists()


def test_a_sold_box_leaves_and_comes_back(box, films, people):
    removing.let_go(box, "sold", got=30)
    document = json.loads(json.dumps(Export(people["robin"], [films], let_go=True).document))
    things = document["collections"][0]["items"]
    there = Collection.objects.create(owner=people["alex"], name="There", type=films.type)
    records = [("hoardstuff", record_of(thing, "Films", 1, "$", None)) for thing in things]
    bring_in(there, records, by=people["alex"])
    assert not there.items.exists()
    sold = Item.everything.get(collection=there, title="Alien Quadrilogy")
    assert Item.everything.filter(box=sold, gone="sold").count() == 2


def test_lending_a_box_lends_what_is_in_it(client, box, films, people):
    films.memberships.create(user=people["sam"], role="viewer")
    alien, aliens = box.contents.order_by("pk")
    lending.keep(Loan(item=alien, name="Kim", copies=1))
    assert (lending.free_of(alien), lending.free_of(aliens), lending.free_of(box)) == (1, 2, 2)
    lending.keep(Loan(item=box, name="Jo from work", copies=2))
    assert (lending.free_of(alien), lending.free_of(aliens), lending.free_of(box)) == (0, 0, 0)
    with pytest.raises(lending.NotFree):
        lending.keep(Loan(item=aliens, name="Kim"))
    client.force_login(people["robin"])
    page = client.get(aliens.href).text
    assert "Jo from work</strong> has it" in page and "with the box set it is in" in page
    assert "2 of 2 lent out" not in page
    assert "with the box set" not in client.get(box.href).text
    assert "2 things are lent out. 2 people have something of yours." in client.get(reverse("loans")).text
    found = client.get(reverse("search"), {"lent": "out"}).context["page"]
    assert titles(found) == ["Alien", "Alien Quadrilogy", "Aliens"]
    client.force_login(people["sam"])
    page = client.get(aliens.href).text
    assert "lent out" in page and "Jo from" not in page


def test_what_is_in_a_box_needs_no_price(client, box, add, people):
    heat = add("Heat", price=Decimal(5))
    boxes.fill(box, [heat], by=people["robin"])
    add("Ran")
    client.force_login(people["robin"])
    found = client.get(reverse("report")).context
    assert {line.item.title for room in found["rooms"] for line in room.lines} == {"Alien Quadrilogy", "Heat", "Ran"}
    assert (found["total"], found["unknown"], found["sum"]) == (3, 1, 45)
    assert "In it: Alien, Aliens" in client.get(reverse("report")).text
    assert "for 2 of 3 things" in client.get(reverse("statistics")).text


def test_a_box_in_public(client, box, films):
    films.public_token = "token"
    films.save()
    page = client.get(reverse("public", args=["token"]))
    assert titles(page.context["page"]) == ["Alien Quadrilogy"]
    alien = box.contents.first()
    inside = reverse("public_item", args=["token", alien.pk])
    page = client.get(reverse("public_item", args=["token", box.pk])).text
    assert inside in page and "Change what" not in page and "box set</a>" not in page
    page = client.get(inside).text
    assert reverse("public_item", args=["token", box.pk]) in page and "Take it out" not in page


def test_a_list_shows_only_what_is_on_it(client, box, people):
    alien = box.contents.first()
    found = Lists(people["robin"]).named("Best")
    put(found, [alien.pk])
    found.public_token = "listed"
    found.save()
    page = client.get(reverse("public_list_item", args=["listed", alien.pk]))
    assert page.status_code == 200 and "Quadrilogy" not in page.text
    assert "Quadrilogy" not in client.get(reverse("public_list", args=["listed"])).text


def test_a_box_leaves_and_comes_back(box, films, people):
    document = Export(people["robin"], [films]).document
    things = json.loads(json.dumps(document))["collections"][0]["items"]
    assert [thing.get("box", {}).get("id") for thing in things].count(box.pk) == 2
    there = Collection.objects.create(owner=people["alex"], name="There", type=films.type)
    records = [("hoardstuff", record_of(thing, "Films", 1, "$", None)) for thing in reversed(things)]
    bring_in(there, records, by=people["alex"])
    assert there.items.count() == 3
    assert titles(there.items.get(title="Alien Quadrilogy").contents.all()) == ["Alien", "Aliens"]
    # A second time, nothing is added.
    assert not bring_in(there, records, by=people["alex"]).added


# ---- seasons


@pytest.mark.parametrize(
    ("typed", "numbers", "shown"),
    [
        ("1-3, 5", ["1", "2", "3", "5"], "1–3, 5"), ("2", ["2"], "2"), ("0, 1", ["0", "1"], "1 and specials"),
        ("specials", ["0"], "specials"), ("season 2 and 4", ["2", "4"], "2, 4"), ("1–2", ["1", "2"], "1–2"),
    ],
)  # fmt: skip
def test_typing_seasons(typed, numbers, shown):
    assert seasons.parse(typed) == numbers and seasons.shown(numbers) == shown
    assert seasons.parse(shown) == numbers  # as the form shows it again


@pytest.mark.parametrize("typed", ["all", "3-1", "1-900", "99999", "²"])
def test_what_is_not_a_season(typed):
    with pytest.raises(seasons.BadSeasons):
        seasons.parse(typed)


@pytest.mark.parametrize(
    ("title", "found"),
    [
        ("The Wire: The Complete Second Season [DVD]", ("The Wire [DVD]", ["2"], False)),
        ("The Wire - Season 3 (DVD)", ("The Wire (DVD)", ["3"], False)),
        ("The Wire (Season 3) [DVD]", ("The Wire [DVD]", ["3"], False)),
        ("The Wire: Seasons 1-3", ("The Wire", ["1", "2", "3"], False)),
        ("Sherlock Series Two", ("Sherlock", ["2"], False)),
        ("The Wire: The Complete Series", ("The Wire", [], True)),
        ("Series 7: The Contenders", ("Series 7: The Contenders", [], False)),
        ("Season of the Witch", ("Season of the Witch", [], False)),
        ("The Three Seasons", ("The Three Seasons", [], False)),
    ],
)  # fmt: skip
def test_seasons_in_a_title(title, found):
    assert seasons.from_shop(title) == found


def season(add, *numbers, count=5, **more):
    data = {"seasons": [str(n) for n in numbers], "season_count": count}
    return add("The Wire", maker="David Simon", data=data, **more)


def test_what_is_missing(client, add, films, people):
    films.memberships.create(user=people["sam"], role="member")
    first, third = season(add, 1), season(add, 3)
    season(add, 4, owner=people["sam"])  # hers doesn't fill a gap in Robin's
    client.force_login(people["robin"])
    page = client.get(first.href)
    assert page.context["series_sets"]["missing"] == "seasons 2, 4–5"
    assert third.href in page.text and "This set has season 1." in page.text
    assert not page.context["twins"]
    search = reverse("search")
    assert client.get(search, {"seasons": "missing"}).context["page"].paginator.count == 3
    rest = season(add, 2, 4, 5)
    assert client.get(rest.href).context["series_sets"]["complete"]
    assert client.get(search, {"seasons": "missing"}).context["page"].paginator.count == 1
    # On the shelf they stand in order, and say which they are.
    shelf = client.get(reverse("collection", args=[films.pk]), {"view": "list"})
    assert [item.data["seasons"][0] for item in shelf.context["page"]] == ["1", "2", "3", "4"]
    assert "The Wire, season 3" in client.get(reverse("home")).text


def test_the_form_takes_seasons(client, add, people):
    item = season(add, 1, 2, 3)
    client.force_login(people["robin"])
    url = reverse("item_edit", args=[item.pk])
    assert 'value="1-3"' in client.get(url).text
    wrong = client.post(url, {"title": "The Wire", "copies": "1", "data_seasons": "some"})
    assert "Give the numbers" in wrong.text
    client.post(url, {"title": "The Wire", "copies": "1", "data_seasons": "2, 0"})
    item.refresh_from_db()
    assert item.data["seasons"] == ["0", "2"]


def test_picking_seasons(client, films, people, wire):
    client.force_login(people["robin"])
    url = reverse("item_find", args=[films.pk])
    show = client.get(url, {"q": "the wire"}).context["result"].candidates[0]
    assert show.has_editions and show.show
    page = client.get(url, {"editions": show.signed})
    # Only what came out.
    assert [(s["number"], s["year"]) for s in page.context["result"].seasons] == [
        ("0", 2006), ("1", 2002), ("2", 2003), ("3", 2004),
    ]  # fmt: skip
    client.post(reverse("item_quick_add", args=[films.pk]), {"candidate": show.signed, "season": ["2"]})
    second = Item.objects.get()
    assert (second.source_id, second.year, second.maker) == ("tv/1438@2", 2003, "David Simon")
    assert second.data["seasons"] == ["2"] and second.data["season_count"] == 3
    page = client.get(url, {"editions": show.signed})
    assert [bool(s["set"].owned) for s in page.context["result"].seasons] == [False, False, True, False]
    # Several in one set, looked at first.
    check = client.post(reverse("item_new", args=[films.pk]), {"candidate": show.signed, "season": ["1", "3"]})
    assert 'value="1, 3"' in check.text
    data = {"save": "1", "candidate": check.context["candidate"], "title": "The Wire", "data_seasons": "1, 3"}
    client.post(reverse("item_new", args=[films.pk]), {**data, "copies": "1"})
    assert Item.objects.get(source_id="tv/1438").data["seasons"] == ["1", "3"]
    wrong = {"candidate": show.signed, "season": "x"}
    assert client.post(reverse("item_quick_add", args=[films.pk]), wrong).status_code == 404


def test_wishing_for_a_season(client, films, people, wire, add):
    first = season(add, 1, source="tmdb", source_id="tv/1438@1")
    wishes = WishList.objects.create(owner=people["robin"], name="Xmas")
    client.force_login(people["robin"])
    url = reverse("wish_add", args=[wishes.pk])
    show = client.get(url, {"q": "the wire", "type": "dvds"}).context["result"].candidates[0]
    page = client.get(url, {"editions": show.signed, "type": "dvds"})
    assert "Season 3" in page.text and "Nothing found" not in page.text
    assert [s["set"].others for s in page.context["result"].seasons] == [[], [first], [], []]
    client.post(url, {"candidate": show.signed, "season": ["2"], "type": "dvds"})
    wish = wishes.wishes.get()
    assert wish.title == "The Wire, season 2"
    item = into(films, wish, people["robin"])
    assert (item.title, item.called, item.source_id) == ("The Wire", "The Wire, season 2", "tv/1438@2")


def test_a_refresh_brings_new_seasons_but_never_puts_them_in_the_set(films, people, wire, add):
    item = season(add, 1, 2, 3, count=3, source="tmdb", source_id="tv/1438")
    wire.answers["3/tv/1438"] = {
        **SHOW,
        "seasons": [*SHOW["seasons"][:4], {"season_number": 4, "air_date": "2006-09-10"}],
    }
    item.collection = films
    assert refresh(item)
    item.refresh_from_db()
    assert (item.data["season_count"], item.data["seasons"]) == (4, ["1", "2", "3"])
    one = season(add, 2, source="tmdb", source_id="tv/1438@2")
    one.collection = films
    refresh(one)
    one.refresh_from_db()
    assert (one.year, one.source_id, one.data["seasons"]) == (2003, "tv/1438@2", ["2"])


@pytest.mark.parametrize(
    ("shop", "held"),
    [("The Wire: The Complete Second Season", ["2"]), ("The Wire: The Complete Series (DVD)", ["1", "2", "3"])],
)
def test_scanning_a_season(client, films, people, wire, shop, held):
    wire.answers["upcitemdb"] = {"items": [{"title": shop, "ean": "0026359234521"}]}
    found = lookup.find("screen", "026359234521")
    assert found.candidates[0].title == "The Wire"
    client.force_login(people["robin"])
    client.post(reverse("item_quick_add", args=[films.pk]), {"candidate": found.candidates[0].signed})
    assert Item.objects.get().data["seasons"] == held


def test_an_imported_season_is_filled_in(films, people, wire):
    record = Record(title="The Wire", year=2004, data={"seasons": ["2"]})
    first = bring_in(films, [("dvd-profiler", record)], by=people["robin"]).added[0]
    fill(first)
    first.refresh_from_db()
    assert (first.source_id, first.year, first.data["season_count"]) == ("tv/1438@2", 2004, 3)
    assert not bring_in(films, [("dvd-profiler", record)], by=people["robin"]).added
    other = Record(title="The Wire", data={"seasons": ["3"]})
    assert bring_in(films, [("dvd-profiler", other)], by=people["robin"]).added


def test_wikidata_knows_how_many_there_are(db, web):
    entity = {
        "id": "Q478360", "labels": {"en": {"value": "The Wire"}},
        "claims": {
            "P31": [{"mainsnak": {"datavalue": {"value": {"id": "Q5398426"}}}}],
            "P2437": [{"mainsnak": {"datavalue": {"value": {"amount": "+5"}}}}],
        },
    }  # fmt: skip
    web.answers |= {
        "list=search": {"query": {"search": [{"title": "Q478360"}]}},
        "action=wbgetentities": {"entities": {"Q478360": entity}},
    }
    show = lookup.find("screen", "the wire").candidates[0]
    assert show.has_editions and list(lookup.editions(show, lookup.Words()).seasons) == [1, 2, 3, 4, 5]
    again = lookup.again("wikidata", "Q478360@2", "screen")
    assert again.source_id == "Q478360@2" and "seasons" not in again.data
