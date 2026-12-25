"""Codes on things and places: whose a scan finds, putting them on, and scanning things into a box."""

import json
from decimal import Decimal

import pytest
from django.urls import reverse

from hoardstuff.inventory import boxes, places, removing, tags
from hoardstuff.inventory.models import Collection, CollectionType, Item, Place, Tag


@pytest.fixture
def box(people):
    return places.from_text("Storage > Box 1", people["robin"])


def scan(client, text, **more):
    return client.get(reverse("scan"), {"q": text, **more})


def put(client, thing, code, **more):
    name = "place_tags" if isinstance(thing, Place) else "item_tags"
    return client.post(reverse(name, args=[thing.pk]), {"code": code, **more})


def codes(thing):
    return [tag.code for tag in thing.tags.all()]


# ---- what a scan opens


def test_a_tag_opens_the_very_thing_and_not_its_twin(robin, shelf, book):
    twin = Item.objects.create(collection=shelf, title=book.title, identifier=book.identifier)
    put(robin, twin, "0001")
    assert scan(robin, "0001")["Location"] == twin.href
    assert len(scan(robin, book.identifier).context["found"]) == 2


@pytest.mark.parametrize("read", ["https://qr.example/aB1", " https://qr.example/aB1\x1d", "HTTPS://QR.EXAMPLE/AB1"])
def test_a_sticker_can_hold_anything(robin, book, read):
    put(robin, book, "https://qr.example/aB1")
    assert scan(robin, read)["Location"] == book.href


def test_two_stickers_can_differ_only_in_small_letters(robin, shelf, book):
    other = Item.objects.create(collection=shelf, title="Dune")
    put(robin, book, "aB1")
    Tag.objects.create(item=other, code="ab1")
    assert scan(robin, "aB1")["Location"] == book.href and scan(robin, "ab1")["Location"] == other.href
    assert scan(robin, "AB1").status_code == 200


def test_an_unknown_code_can_go_on_something_or_wait_for_what_is_added(robin, shelf, book):
    page = scan(robin, "0002")
    assert page.context["unknown"] and f"{reverse('tag_put')}?code=0002" in page.text
    assert "?tag=0002" in page.context["adding"][0].adding_href
    assert scan(robin, "dune")["Location"].startswith(reverse("search"))
    assert scan(robin, "dune", scanned=1).context["unknown"]
    found = robin.get(reverse("tag_put"), {"code": "0002", "q": "hobbit"})
    assert found.context["found"] == [book] and reverse("item_tags", args=[book.pk]) in found.text


def test_what_is_added_next_gets_the_code_once(robin, shelf):
    new = reverse("item_new", args=[shelf.pk])
    assert "gets the code 0003" in robin.get(new, {"tag": "0003"}).text
    for title in ("First", "Second"):
        robin.post(new, {"save": 1, "title": title, "copies": 1})
    assert codes(Item.objects.get(title="First")) == ["0003"] and not codes(Item.objects.get(title="Second"))
    robin.get(new, {"tag": "0004"})
    assert "0004" not in robin.get(new, {"tag": ""}).text


def test_searching_finds_a_code_too(robin, book):
    put(robin, book, "0001")
    assert robin.get(reverse("search"), {"q": "0001"}).context["page"].object_list == [book]


def test_what_was_sold_no_longer_holds_its_code(robin, shelf, book):
    put(robin, book, "0001")
    removing.let_go(book, "sold")
    assert scan(robin, "0001").context["unknown"]
    other = Item.objects.create(collection=shelf, title="Dune")
    put(robin, other, "0001")
    assert codes(other) == ["0001"]


# ---- who sees what


def test_a_code_tells_a_stranger_nothing(client, people, book, box):
    book.tags.create(code="0001")
    box.tags.create(code="0002")
    client.force_login(people["sam"])
    for code in ("0001", "0002"):
        page = scan(client, code)
        assert page.context["unknown"] and "Hobbit" not in page.text and "Box 1" not in page.text
    for name, thing in (("item_tags", book), ("place_tags", box), ("place_scan", box)):
        assert client.get(reverse(name, args=[thing.pk])).status_code == 404
        assert client.post(reverse(name, args=[thing.pk]), {"code": "x", "q": "x"}).status_code == 404


def test_a_friend_finds_the_thing_but_not_its_codes_or_place(client, people, shelf, book, box):
    shelf.memberships.create(user=people["sam"], role="viewer")
    book.tags.create(code="sticker-77")
    Item.objects.update(place=box)
    client.force_login(people["sam"])
    assert scan(client, "sticker-77")["Location"] == book.href
    page = client.get(book.href).text
    assert "sticker-77" not in page and "Box 1" not in page
    assert put(client, book, "0009").status_code == 403
    assert client.post(reverse("label_things"), {"items": book.pk}).status_code == 403
    assert not client.get(reverse("labels"), {"things": book.pk, "size": "cut"}).context["sheets"]


def test_a_public_page_never_shows_codes(client, shelf, book):
    book.tags.create(code="sticker-77")
    shelf.public_token = "t" * 43
    shelf.save()
    assert "sticker-77" not in client.get(reverse("public_item", args=[shelf.public_token, book.pk])).text


def test_two_people_can_use_the_same_numbers(client, people, shelf, book):
    """Each opens their own, also when they see the other's."""
    shelf.memberships.create(user=people["sam"], role="viewer")
    films = Collection.objects.create(owner=people["sam"], name="Films", type=CollectionType.objects.get(slug="dvds"))
    film = films.items.create(title="Alien")
    book.tags.create(code="0001")
    client.force_login(people["sam"])
    put(client, film, "0001")
    assert codes(film) == ["0001"] and codes(book) == ["0001"]
    assert scan(client, "0001")["Location"] == film.href


# ---- putting them on


def test_a_code_is_only_on_one_thing(robin, shelf, book, box):
    other = Item.objects.create(collection=shelf, title="Dune")
    put(robin, book, "0001")
    page = put(robin, other, "0001")
    assert "on The Hobbit already" in page.text and not codes(other)
    put(robin, other, "0001", instead=1)
    assert codes(other) == ["0001"] and not codes(book)
    assert "Box 1 already" in put(robin, book, box.code, instead=1).text  # the label of a place stays with it
    put(robin, book, "0002")
    robin.post(reverse("item_tags", args=[book.pk]), {"remove": book.tags.get().pk})
    assert not codes(book)


def test_a_products_barcode_is_no_tag(robin, shelf, book):
    assert "barcode of a product" in put(robin, book, book.identifier).text
    assert "Scan or type" in put(robin, book, " ").text and "too long" in put(robin, book, "x" * 501).text
    assert not codes(book)


def test_a_tag_sets_one_of_several_copies_apart_unless_it_is_for_all(robin, shelf):
    cards = Item.objects.create(collection=shelf, title="Island", copies=5, price=Decimal(5))
    put(robin, cards, "0001", which="one")
    cards.refresh_from_db()
    one = Item.objects.get(title="Island", copies=1)
    assert cards.copies == 4 and codes(one) == ["0001"] and not codes(cards)
    put(robin, cards, "0002", which="all")
    assert codes(cards) == ["0002"] and Item.objects.count() == 2
    put(robin, cards, "0001", which="one")  # refused, so nothing is set apart either
    assert Item.objects.count() == 2


def test_a_place_can_have_a_sticker_of_its_own(robin, box):
    put(robin, box, "0009")
    assert scan(robin, "0009")["Location"] == reverse("place", args=[box.pk])


# ---- labels


def test_labels_for_things_open_them_at_any_address(robin, shelf, book):
    answer = robin.post(reverse("label_things"), {"items": f"{book.pk}"})
    page = robin.get(answer["Location"] + "&size=cut")
    label = page.context["sheets"][0][0]
    assert label.name == "The Hobbit" and codes(book) == [label.code]
    assert robin.get(reverse("at", args=[label.code]))["Location"] == book.href
    assert scan(robin, f"http://old.example/at/{label.code}")["Location"] == book.href
    robin.post(reverse("label_things"), {"items": f"{book.pk}"})
    assert codes(book) == [label.code]


def test_labels_without_a_name_can_be_stuck_on_first(robin, book):
    page = robin.get(reverse("labels"), {"bare": 12, "size": "cut"})
    made = [label.code for sheet in page.context["sheets"] for label in sheet]
    assert len(set(made)) == 12 and not Tag.objects.exists()
    unknown = robin.get(reverse("at", args=[made[0]]), follow=True)
    assert unknown.context["unknown"] and unknown.context["tag"] == made[0]
    put(robin, book, made[0])
    assert robin.get(reverse("at", args=[made[0]]))["Location"] == book.href


@pytest.mark.parametrize("page", ["labels", "tags"])
def test_people_hear_about_the_address_before_they_make_labels(robin, book, page):
    address = reverse("labels") if page == "labels" else reverse("item_tags", args=[book.pk])
    assert "Settle on your server's address first" in robin.get(address).text


# ---- scanning things into a place


def into(client, here, code="", **more):
    asked = {"q": code, **more}
    page = client.post(reverse("place_scan", args=[here.pk]), asked, headers={"X-Fragment": "1"})
    return page.context["answer"]


def test_scanning_moves_things_and_can_be_undone(robin, people, book, box):
    study = places.from_text("Study", people["robin"])
    Item.objects.update(place=study)
    put(robin, book, "0001")
    assert "It was in Study" in into(robin, box, "0001").says
    book.refresh_from_db()
    assert book.place == box
    assert into(robin, box, book.identifier).kind == "problem"  # there already
    into(robin, box, undo=book.pk)
    book.refresh_from_db()
    assert book.place == study
    assert into(robin, box, undo=book.pk).kind == "problem"
    assert into(robin, box, book.identifier).kind == "done"


def test_a_barcode_that_several_have_asks_which(robin, people, shelf, book, box):
    study = places.from_text("Study", people["robin"])
    twin = Item.objects.create(collection=shelf, title=book.title, identifier=book.identifier, place=study)
    answer = into(robin, box, book.identifier)
    assert answer.kind == "ask" and set(answer.things) == {book, twin}
    assert {thing.where for thing in answer.things} == {None, study}
    into(robin, box, item=twin.pk)
    twin.refresh_from_db()
    assert twin.place == box
    assert into(robin, box, book.identifier).kind == "done"  # only one is still elsewhere


def test_some_of_several_copies_can_move(robin, shelf, book, box):
    Item.objects.update(copies=3)
    assert into(robin, box, book.identifier).kind == "ask"
    into(robin, box, item=book.pk, count=2)
    book.refresh_from_db()
    moved = Item.objects.get(place=box)
    assert (book.copies, moved.copies) == (1, 2)


def test_what_is_in_a_box_set_moves_with_it(robin, people, shelf, box):
    whole = shelf.items.create(title="All of them")
    part = shelf.items.create(title="Part one", identifier="9780441013593")
    boxes.fill(whole, [part], by=people["robin"])
    assert "All of them" in into(robin, box, "9780441013593").says
    assert set(Item.objects.filter(place=box)) == {whole, part}


def test_a_scanned_place_asks_whether_it_is_next_or_goes_in(robin, people, box):
    other = places.from_text("Box 2", people["robin"])
    answer = into(robin, box, f"https://x.example/at/{other.code}")
    assert answer.kind == "ask" and answer.place == other
    page = robin.post(reverse("place_scan", args=[box.pk]), {"q": other.code})
    assert 'name="inside"' in page.text
    into(robin, box, inside=other.pk)
    other.refresh_from_db()
    assert other.parent == box
    assert into(robin, other, inside=box.parent_id).kind == "problem"  # it can't go in itself
    assert into(robin, box, box.code).kind == "problem"
    for here, scanned in ((other, box), (box, other)):  # neither in what is inside it, nor where it is already
        page = robin.post(reverse("place_scan", args=[here.pk]), {"q": scanned.code})
        assert page.context["answer"].place == scanned and 'name="inside"' not in page.text


def test_only_what_someone_may_move_moves(client, people, shelf, book):
    shelf.memberships.create(user=people["sam"], role="member")
    den = places.from_text("Den", people["sam"])
    client.force_login(people["sam"])
    assert "isn't yours to move" in into(client, den, book.identifier).says
    assert into(client, den, item=book.pk).kind == "problem"
    assert "Nothing you can see" in into(client, den, "0404").says
    book.refresh_from_db()
    assert book.place is None


def test_it_works_without_scripts(robin, book, box):
    page = robin.post(reverse("place_scan", args=[box.pk]), {"q": book.identifier}, follow=True)
    assert "The Hobbit is in Box 1 now." in page.text and page.context["log"][0]["item"] == book


# ---- taking them along


def test_an_export_has_the_codes_only_for_who_may_know_them(client, people, shelf, book):
    shelf.memberships.create(user=people["sam"], role="viewer")
    book.tags.create(code="sticker-77")
    for name, there in (("robin", True), ("sam", False)):
        client.force_login(people[name])
        page = client.get(reverse("export_file"), {"format": "json", "collection": shelf.pk})
        told = page.content
        assert json.loads(told) and (b"sticker-77" in told) is there


def test_a_tag_is_found_the_same_however_its_barcode_is_read():
    assert tags.key_of("0036000291452") == tags.key_of("036000291452")
