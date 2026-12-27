"""The copies of one card: shown together, each with its own photo and notes, and counted per place. The photos here
are drawn."""

import io
from decimal import Decimal
from importlib import import_module

import pytest
import requests
from django.apps import apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.urls import reverse
from PIL import Image, ImageDraw

from hoardstuff.bundles import keeping as bundles
from hoardstuff.bundles.kinds import named
from hoardstuff.exporting.gather import Export
from hoardstuff.inventory import copies, covers, details, places, whereabouts
from hoardstuff.inventory.models import Action, Collection, CollectionType, Item, Picture
from hoardstuff.lending.models import Loan

from .conftest import Answer
from .test_lego_and_cards import BOLT_2010

FOREST = {
    "title": "Forest", "maker": "Magic: The Gathering", "source": "scryfall", "source_id": "aaaa-1",
    "series": "Bloomburrow", "series_number": "280", "year": 2024,
}  # fmt: skip
TABLE, CARD = (150, 120, 90), (30, 60, 160)
CORNERS = [(25, 20), (75, 20), (75, 72.4), (25, 72.4)]  # of the card in photo(), in percent


@pytest.fixture(autouse=True)
def _own_folder(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def binder(people):
    kind = CollectionType.objects.get(slug="card-games")
    return Collection.objects.create(owner=people["robin"], name="Binder", type=kind)


@pytest.fixture
def forest(binder):
    return Item.objects.create(collection=binder, copies=4, price=20, **FOREST)


@pytest.fixture
def house(people):
    """Two boxes that are Robin's own."""
    return [places.from_text(f"Home > {name}", people["robin"]) for name in ("Long box", "Tin")]


def photo(size=(600, 800)) -> SimpleUploadedFile:
    """A blue card on a brown table."""
    image, out = Image.new("RGB", size, TABLE), io.BytesIO()
    ImageDraw.Draw(image).rectangle([(x * size[0] / 100, y * size[1] / 100) for x, y in CORNERS[::2]], fill=CARD)
    image.save(out, "PNG")
    return SimpleUploadedFile("card.png", out.getvalue(), "image/png")


def cut(**more) -> dict:
    """What the page sends."""
    names = ("one", "two", "three", "four")
    corners = {f"{name}_{axis}": at for name, corner in zip(names, CORNERS, strict=True)
               for axis, at in zip("xy", corner, strict=True)}  # fmt: skip
    return {"picture": photo(), "side": "front", "which": "one"} | corners | more


def publish(item) -> Picture:
    """Gives a card the picture that its source has."""
    picture = covers.add(item, Image.new("RGB", (630, 880), (200, 30, 30)), source_url="https://example.org/card.jpg")
    covers.show(item, picture)
    item.save()
    return picture


def undo(client):
    return client.post(reverse("undo", args=[Action.objects.first().pk]), follow=True)


# ---- which are one card


def test_finish_grade_and_language_do_not_make_another_card_but_a_printing_does(binder, forest):
    foil = Item.objects.create(collection=binder, data={"finish": "Foil", "language": "Japanese"}, **FOREST)
    other = Item.objects.create(collection=binder, **FOREST | {"source_id": "aaaa-2", "series_number": "281"})
    assert copies.one_card(forest, foil) and not copies.one_card(forest, other)


def test_a_card_typed_by_hand_goes_by_its_set_and_number(binder):
    typed = {"title": "Forest", "maker": "Magic: The Gathering", "series": "Bloomburrow"}
    one, two, three, unsure = (
        Item.objects.create(collection=binder, **typed, **more)
        for more in ({"series_number": "280"}, {"series_number": "280"}, {"series_number": "281"}, {})
    )
    assert copies.one_card(one, two) and not copies.one_card(one, three)
    assert unsure.card_key == "" and not copies.one_card(unsure, unsure)


def test_books_have_no_card_key(book):
    assert book.card_key == ""


def test_the_migration_tells_cards_that_were_there(binder, forest, book):
    typed = Item.objects.create(
        collection=binder, title="Elf", maker="Magic", series="Alpha", series_number="7", data={"parallel": "Gold"}
    )
    known = {item.pk: item.card_key for item in (forest, book, typed)}
    Item.objects.update(card_key="")
    fill = import_module("hoardstuff.inventory.migrations.0022_card_copies").tell_cards
    fill(apps, connection.schema_editor())
    assert {item.pk: item.card_key for item in Item.objects.all()} == known and all((known[forest.pk], known[typed.pk]))


# ---- one tile for all copies


def tiles(client, shelf, **asked) -> list[tuple[int, int]]:
    page = client.get(reverse("collection", args=[shelf.pk]), asked)
    return sorted((item.pk, item.times) for item in page.context["page"].object_list)


def test_a_binder_shows_one_tile_for_all_copies_and_the_list_each(robin, binder, forest):
    foil = Item.objects.create(collection=binder, data={"finish": "Foil"}, **FOREST)
    assert tiles(robin, binder, view="covers") == [(forest.pk, 5)]
    listed = tiles(robin, binder, view="list")
    assert [pk for pk, _times in listed] == [forest.pk, foil.pk]
    # What is filtered counts by itself.
    assert tiles(robin, binder, view="covers", only="Foil") == [(foil.pk, 1)]


def test_what_others_have_has_a_tile_of_its_own(robin, people, binder, forest):
    binder.memberships.create(user=people["sam"], role="member")
    theirs = Item.objects.create(collection=binder, owner=people["sam"], copies=2, **FOREST)
    assert tiles(robin, binder, view="covers") == [(forest.pk, 4), (theirs.pk, 2)]


def test_a_public_page_shows_each_copy_and_no_photo_or_place(client, binder, forest, people, house):
    publish(forest)
    foil = Item.objects.create(collection=binder, data={"finish": "Foil"}, place=house[0], **FOREST)
    client.force_login(people["robin"])
    client.post(reverse("copy_photo", args=[forest.pk]), cut(which="all"))
    client.logout()
    Collection.objects.update(public_token="abc")
    shown = client.get(reverse("public", args=["abc"])).text
    assert reverse("public_item", args=["abc", foil.pk]) in shown
    page = client.get(reverse("public_item", args=["abc", forest.pk])).text
    own = forest.pictures.get(source_url="")
    assert not any(said in page for said in ("copies of this card", "Where they are", "Long box", own.name))


# ---- a photo of one copy


def test_a_photo_of_one_out_of_four_makes_that_one_a_copy_of_its_own(robin, forest):
    published = publish(forest)
    answer = robin.post(reverse("copy_photo", args=[forest.pk]), cut(), follow=True)
    apart = Item.objects.exclude(pk=forest.pk).get()
    forest.refresh_from_db()
    assert (forest.copies, apart.copies) == (3, 1) and (forest.price, apart.price) == (15, 5)
    own = apart.pictures.get(source_url="")
    # The published picture stays the cover, and what lay around the card is gone.
    assert apart.pictures.get(name=apart.cover).source_url == published.source_url
    with Image.open(own_file(own)) as kept:
        assert abs(kept.width / kept.height - 63 / 88) < 0.02
        for at in ((4, 4), (kept.width - 5, kept.height - 5), (kept.width // 2, kept.height // 2)):
            assert all(abs(a - b) < 30 for a, b in zip(kept.convert("RGB").getpixel(at), CARD, strict=True))
    assert "All 4 copies of this card" in answer.text and own.small in answer.text
    # The other copy's page shows it too.
    assert own.small in robin.get(reverse("item", args=[forest.pk])).text
    undo(robin)
    forest.refresh_from_db()
    assert (forest.copies, forest.price) == (4, 20) and Item.objects.count() == 1


def own_file(picture):
    from django.core.files.storage import default_storage

    return default_storage.open(covers.path(picture.name))


def test_a_photo_can_be_of_all_of_them_or_of_the_only_one(robin, forest):
    robin.post(reverse("copy_photo", args=[forest.pk]), cut(which="all"))
    assert Item.objects.count() == 1 and forest.pictures.count() == 1
    Item.objects.update(copies=1)
    robin.post(reverse("copy_photo", args=[forest.pk]), cut(side="back"))
    assert Item.objects.count() == 1
    assert [picture.caption for picture in forest.pictures.order_by("pk")] == ["The front", "The back"]


def test_without_javascript_the_server_finds_the_card(robin, forest):
    robin.post(reverse("copy_photo", args=[forest.pk]), {"picture": photo(), "side": "front", "which": "all"})
    with Image.open(own_file(forest.pictures.get())) as kept:
        assert abs(kept.width / kept.height - 63 / 88) < 0.02
        assert all(abs(a - b) < 40 for a, b in zip(kept.convert("RGB").getpixel((8, 8)), CARD, strict=True))


@pytest.mark.parametrize(
    "wrong", [{"picture": SimpleUploadedFile("x.png", b"no picture")}, {"side": "inside"}, {"one_x": "900"}]
)
def test_a_photo_that_cannot_be_used_changes_nothing(robin, forest, wrong):
    if "one_x" in wrong:
        wrong |= {"two_x": "900"}
    assert robin.post(reverse("copy_photo", args=[forest.pk]), cut(**wrong)).status_code == 200
    forest.refresh_from_db()
    assert forest.copies == 4 and not Picture.objects.exists()


def test_corners_in_one_spot_are_refused(robin, forest):
    flat = {f"{name}_{axis}": 10 for name in ("one", "two", "three", "four") for axis in "xy"}
    answer = robin.post(reverse("copy_photo", args=[forest.pk]), cut(**flat))
    assert "This part can&#x27;t be used" in answer.text and not Picture.objects.exists()


def test_only_who_may_change_a_card_adds_a_photo(client, people, binder, forest, book):
    binder.memberships.create(user=people["sam"], role="viewer")
    client.force_login(people["sam"])
    assert client.post(reverse("copy_photo", args=[forest.pk]), cut()).status_code == 403
    client.force_login(people["robin"])
    assert client.get(reverse("copy_photo", args=[book.pk])).status_code == 404
    assert client.get(reverse("copy_photo", args=[forest.pk])).status_code == 200
    assert not Picture.objects.exists()


def test_a_card_without_a_source_shows_the_photo_as_its_cover(robin, binder):
    typed = Item.objects.create(collection=binder, title="Forest", series="Bloomburrow", series_number="280")
    robin.post(reverse("copy_photo", args=[typed.pk]), cut())
    typed.refresh_from_db()
    assert typed.cover == typed.pictures.get().name


def test_nothing_is_counted_with_a_copy_that_has_a_photo(robin, binder, forest):
    robin.post(reverse("copy_photo", args=[forest.pk]), cut())
    apart = Item.objects.exclude(pk=forest.pk).get()
    page = robin.get(reverse("item", args=[forest.pk])).text
    assert "Count it with this one" not in page
    robin.post(reverse("item_one_more", args=[apart.pk]))
    forest.refresh_from_db(), apart.refresh_from_db()
    assert (forest.copies, apart.copies) == (4, 1)  # the one more is with those without a photo
    forest.delete()
    robin.post(reverse("item_one_more", args=[apart.pk]))
    assert [item.copies for item in Item.objects.order_by("pk")] == [1, 1]


# ---- while scanning


def test_a_scanned_card_keeps_its_photo_and_the_rest_are_counted(robin, binder, people, monkeypatch):
    both = BOLT_2010 | {"finishes": ["nonfoil", "foil"]}
    monkeypatch.setattr(requests, "get", lambda url, **more: Answer({"data": [both]}))
    find, add = reverse("item_find", args=[binder.pk]), reverse("item_quick_add", args=[binder.pk])
    signed = robin.get(find, {"title": "Lightning Bolt", "number": "146"}).context["result"].candidates[0].signed

    def scan(many, **more):
        robin.post(add, {"candidate": signed, "finish": "Foil", "copies": str(many)} | more)
        return [(item.copies, len(copies.own_photos(item))) for item in Item.objects.order_by("pk")]

    assert scan(3, photo=photo()) == [(1, 1), (2, 0)]
    assert scan(2, photo=photo()) == [(1, 1), (3, 0), (1, 1)]
    assert scan(1) == [(1, 1), (4, 0), (1, 1)]
    assert scan(1, photo=SimpleUploadedFile("x.jpg", b"broken")) == [(1, 1), (5, 0), (1, 1)]
    undo(robin)
    assert Item.objects.get(copies__gt=1).copies == 4
    pile = Item.objects.get(copies=4)
    robin.post(reverse("item_one_more", args=[pile.pk]), {"adding": "1", "photo": photo()})
    assert len(copies.own_photos(Item.objects.order_by("-pk")[0])) == 1
    pile.refresh_from_db()
    assert pile.copies == 4


# ---- where they are


def spread(client, item, many, place, source=None):
    asked = {"many": many, "from": (source or item).pk, "to": place.pk if place else ""}
    return client.post(reverse("item_spread", args=[item.pk]), asked, follow=True)


def rows(answer) -> list[tuple]:
    return [(row.many, row.place.name if row.place else row.says) for row in answer.context["whereabouts"]]


def test_forests_in_two_boxes_always_add_up(robin, forest, house):
    box, tin = house
    Item.objects.update(copies=200, price=40)
    assert rows(robin.get(reverse("item", args=[forest.pk]))) == [(200, "No place yet")]
    assert rows(spread(robin, forest, 120, box)) == [(120, "Long box"), (80, "No place yet")]
    assert rows(spread(robin, forest, 50, tin)) == [(120, "Long box"), (50, "Tin"), (30, "No place yet")]
    boxed = Item.objects.get(place=box)
    # More of them in a box that has some are counted there, with their share of the price.
    assert rows(spread(robin, forest, 20, tin, source=boxed)) == [(100, "Long box"), (70, "Tin"), (30, "No place yet")]
    assert Item.objects.count() == 3 and sum(item.price for item in Item.objects.all()) == Decimal(40)
    assert Item.objects.get(place=tin).price == Decimal(14)
    undo(robin)
    assert Item.objects.get(place=tin).copies == 50 and Item.objects.get(place=box).copies == 120
    # All that are left just get a place.
    assert rows(spread(robin, forest, 9999, box))[0] == (150, "Long box")
    assert tiles(robin, forest.collection, view="covers")[0][1] == 200


def test_copies_that_differ_are_not_counted_together_by_moving(robin, binder, forest, house):
    signed = Item.objects.create(collection=binder, place=house[0], signed=True, notes="By the artist", **FOREST)
    spread(robin, forest, 1, house[0])
    signed.refresh_from_db()
    assert signed.copies == 1 and Item.objects.count() == 3


def test_moving_asks_whether_one_may(client, people, binder, forest, house, book):
    binder.memberships.create(user=people["sam"], role="viewer")
    client.force_login(people["sam"])
    assert spread(client, forest, 1, house[0]).status_code == 403
    client.force_login(people["robin"])
    theirs = places.from_text("Attic", people["alex"])
    assert spread(client, forest, 1, theirs).status_code == 404
    assert spread(client, forest, 1, house[0], source=book).status_code == 404
    assert "They are there already" in spread(client, forest, 1, None).text
    forest.refresh_from_db()
    assert forest.copies == 4


def test_a_friend_sees_how_many_but_not_where(client, people, binder, forest, house):
    whereabouts.move(forest, 3, house[0], by=people["robin"])
    binder.memberships.create(user=people["sam"], role="viewer")
    client.force_login(people["sam"])
    page = client.get(reverse("item", args=[forest.pk]))
    assert "All 4 copies of this card" in page.text and "Long box" not in page.text
    # Nor that some have a place and others don't.
    assert {says for _many, says in rows(page)} <= {"With Robin"} and "Put some of them" not in page.text


def test_a_copy_apart_has_its_own_loan_condition_and_line_in_an_export(robin, people, binder, forest, house):
    robin.post(reverse("copy_photo", args=[forest.pk]), cut())
    apart = Item.objects.exclude(pk=forest.pk).get()
    with details.changing(apart, by=people["robin"]):
        apart.condition, apart.notes, apart.place = "worn", "A bent corner", house[1]
    Loan.objects.create(item=apart, borrower=people["sam"])
    page = robin.get(reverse("item", args=[forest.pk])).text
    assert all(said in page for said in ("Worn", "A bent corner", "Lent to Sam", "Tin"))
    forest.refresh_from_db()
    assert not forest.loans.exists() and forest.condition == "" and forest.place is None
    items = Export(people["robin"], [binder]).document["collections"][0]["items"]
    assert sorted((item.get("copies", 1), item.get("notes", "")) for item in items) == [(1, "A bent corner"), (3, "")]


# ---- together with decks


@pytest.fixture
def deck(binder, people):
    return bundles.start(
        named("decks", "deck"), binder, "Elves", {"game": "Magic: The Gathering"}, owner=people["robin"]
    )


def in_deck(deck) -> dict:
    return {row.item.place and row.item.place.name: row.count for row in deck.inside.select_related("item__place")}


def with_decks(answer) -> list[tuple]:
    rows = answer.context["whereabouts"]
    return [
        (row.many, str(row.inside[0].bundle if row.inside else row.place.name if row.place else row.says))
        for row in rows
    ]


def test_a_card_in_a_deck_counts_there_and_the_rest_in_its_box(robin, forest, house, deck):
    Item.objects.update(copies=200)
    spread(robin, forest, 170, house[0])
    deck.place = house[1]
    deck.save()
    put = reverse("item_into", args=[forest.pk])
    robin.post(put, {"into": deck.pk, "count": 40})
    # Those without a place go first, and then the ones that are just as good from the box.
    assert in_deck(deck) == {None: 30, "Long box": 10}
    page = robin.get(reverse("item", args=[forest.pk]))
    assert with_decks(page) == [(40, "Elves"), (160, "Long box")]
    assert "at Home › Tin" in page.text and "Take out of Elves" in page.text
    # Only what is in no deck can be moved.
    boxed = Item.objects.get(place=house[0])
    assert with_decks(spread(robin, forest, 999, house[1], source=boxed)) == [(40, "Elves"), (160, "Tin")]
    assert in_deck(deck) == {None: 30, "Long box": 10}
    assert spread(robin, forest, 1, house[1], source=forest).status_code == 404
    rows = [row.pk for row in deck.inside.all()]
    assert with_decks(robin.post(put, {"out": rows}, follow=True))[-1] == (30, "No place yet")
    assert not deck.inside.exists() and sum(item.copies for item in Item.objects.all()) == 200


def test_a_copy_with_a_photo_goes_in_a_deck_by_itself(robin, forest, deck):
    robin.post(reverse("copy_photo", args=[forest.pk]), cut())
    apart = Item.objects.exclude(pk=forest.pk).get()
    robin.post(reverse("item_into", args=[forest.pk]), {"into": deck.pk, "count": 9})
    assert [(row.item, row.count) for row in deck.inside.all()] == [(forest, 3)]
    robin.post(reverse("item_into", args=[apart.pk]), {"into": deck.pk, "count": 9})
    assert {row.item: row.count for row in deck.inside.all()} == {forest: 3, apart: 1}


def test_a_friend_cannot_take_cards_out_or_see_where_the_deck_is(client, people, binder, forest, house, deck):
    deck.place = house[0]
    deck.save()
    bundles.put(deck, forest, 3)
    binder.memberships.create(user=people["sam"], role="viewer")
    client.force_login(people["sam"])
    page = client.get(reverse("item", args=[forest.pk]))
    assert with_decks(page) == [(3, "Elves"), (1, "With Robin")]
    assert "Long box" not in page.text and "Take them out" not in page.text


def test_scanning_with_a_photo_into_a_deck_puts_all_of_them_in(robin, binder, deck, monkeypatch):
    monkeypatch.setattr(requests, "get", lambda url, **more: Answer({"data": [BOLT_2010]}))
    find, add = reverse("item_find", args=[binder.pk]), reverse("item_quick_add", args=[binder.pk])
    signed = robin.get(find, {"title": "Lightning Bolt", "number": "146"}).context["result"].candidates[0].signed
    robin.post(add, {"candidate": signed, "copies": "3", "photo": photo(), "into": deck.pk})
    assert sorted(row.count for row in deck.inside.all()) == [1, 2]


# ---- nothing is lost when copies move


@pytest.mark.parametrize(
    "noted",
    [
        {"signed": True},
        {"data": {"finish": "Foil"}, "edited": ["data.finish"]},
        {"condition": "mint"},
        {"store": "The card shop"},
        {"notes": "From grandpa"},
    ],
)
def test_moving_copies_never_mixes_them_with_others_that_are_not_just_like_them(robin, binder, house, noted):
    these = Item.objects.create(collection=binder, copies=4, place=house[0], **FOREST | noted)
    Item.objects.create(collection=binder, copies=3, place=house[1], **FOREST)
    robin.post(reverse("item_spread", args=[these.pk]), {"from": these.pk, "to": house[1].pk, "many": 2})
    there = Item.objects.filter(place=house[1]).order_by("pk")
    assert [one.copies for one in there] == [3, 2]
    assert all(getattr(there[1], name) == value for name, value in noted.items())


def test_scanning_some_copies_into_a_box_counts_them_with_those_there(robin, binder, house):
    these, there = (Item.objects.create(collection=binder, copies=4, place=place, **FOREST) for place in house)
    robin.post(reverse("place_scan", args=[house[1].pk]), {"item": these.pk, "count": 2})
    assert dict(Item.objects.values_list("pk", "copies")) == {these.pk: 2, there.pk: 6}


def test_a_land_in_hundreds_of_printings_still_finds_all_its_copies(robin, binder):
    mine = Item.objects.create(collection=binder, **FOREST)
    for n in range(110):
        other = {"source_id": f"x-{n}", "series_number": f"{n}", "year": 1995}
        Item.objects.create(collection=binder, **FOREST | other)
    for n in range(30):
        Item.objects.create(collection=binder, data={"certificate_number": str(n)}, **FOREST)
    shown = robin.get(reverse("item", args=[mine.pk])).context
    assert shown["copies_in_all"] == len(shown["card_copies"]) == 31


def test_a_page_does_not_ask_more_for_each_copy(robin, binder, house, asks):
    made = [Item.objects.create(collection=binder, notes=str(n), place=house[n % 2], **FOREST) for n in range(3)]
    page = reverse("item", args=[made[0].pk])
    asks(robin, page)
    few = asks(robin, page)
    for n in range(12):
        Item.objects.create(collection=binder, notes=f"more {n}", place=house[n % 2], **FOREST)
    assert asks(robin, page) <= few
