"""Art, jewelry and furniture: types that people fill in themselves, with their own pictures."""

import pytest
from django.urls import reverse

from hoardstuff.importing.spreadsheet import guess
from hoardstuff.inventory import copies, looks
from hoardstuff.inventory.models import Collection, CollectionType, Item

pytestmark = pytest.mark.django_db


@pytest.fixture
def make(people):
    def make(slug, *things):
        kind = CollectionType.objects.get(slug=slug)
        shelf = Collection.objects.create(owner=people["robin"], name=f"My {slug}", type=kind)
        return shelf, [Item.objects.create(collection=shelf, **thing) for thing in things]

    return make


@pytest.fixture
def robin(client, people):
    client.force_login(people["robin"])
    return client


def _titles(page) -> list[str]:
    return [item.title for item in page.context["page"]]


def test_the_form_keeps_what_it_asks(robin, make):
    shelf, _ = make("art")
    given = {
        "title": "Harbour", "maker": "Ines Moreau", "copies": 1, "data_format": "Painting", "save": 1,
        "data_medium": "Oil on canvas", "data_shows": "sea, boats", "data_size": "40 × 60 cm",
        "data_commissioned": "Yes", "data_provenance": "Bought at the studio", "signed": "on",
    }  # fmt: skip
    assert robin.post(reverse("item_new", args=[shelf.pk]), given).status_code == 302
    item = shelf.items.get()
    assert item.signed and item.data["shows"] == ["sea", "boats"] and item.data["commissioned"] == "Yes"
    page = robin.get(reverse("item", args=[item.pk])).text
    assert "Oil on canvas" in page and "40 × 60 cm" in page and "Bought at the studio" in page
    assert "Search for it there" not in page  # nobody sells it at Amazon


@pytest.mark.parametrize(
    ("slug", "field", "values", "asked", "found"),
    [
        ("art", "shows", (["Flowers"], ["sea", "flowers"], ["sea"]), "flowers", ["One", "Two"]),
        ("jewelry", "stones", (["Diamond"], ["pearl", "diamond"], None), "diamond", ["One", "Two"]),
        ("jewelry", "metals", (["gold"], ["silver"], ["silver", "gold"]), "silver", ["Three", "Two"]),
    ],
)
def test_one_of_several_values_can_be_picked(robin, make, slug, field, values, asked, found):
    things = zip(("One", "Two", "Three"), values, strict=True)
    shelf, _ = make(slug, *({"title": title, "data": {field: own} if own else {}} for title, own in things))
    address = reverse("collection", args=[shelf.pk])
    page = robin.get(address, {f"data.{field}": asked})
    assert _titles(page) == found
    # The same choice finds the same things in a search.
    assert {i.title for i in robin.get(reverse("search"), {f"data.{field}": asked}).context["page"]} == set(found)
    assert len(_titles(robin.get(address, {f"data.{field}": "nonsense"}))) == 3


def test_things_with_one_title_are_not_taken_for_copies(make):
    _, (one, other, again) = make(
        "art",
        {"title": "Untitled", "maker": "Ines Moreau"},
        {"title": "Untitled.", "maker": "Ines Moreau"},
        {"title": "Harbour", "maker": "Ines Moreau", "data": {"size": "40 × 60 cm"}},
    )
    assert not copies.same(one, other)
    study = Item(collection=again.collection, title="Harbour", maker="Ines Moreau", data={"size": "10 × 15 cm"})
    study.save()
    assert study.work_key == again.work_key and not copies.same(study, again)
    _, (drops, hoops) = make("jewelry", *[{"title": "Gold earrings", "maker": "Lumen"}] * 2)
    assert not copies.same(drops, hoops)


def test_a_public_page_leaves_out_who_had_it_and_the_serial_number(client, make):
    shelf, (watch,) = make(
        "jewelry",
        {"title": "Diver", "data": {"serial_number": "SN-778", "provenance": "From Uncle Bo", "size": "40 mm"}},
    )
    shelf.public_token = "t" * 24
    shelf.save()
    page = client.get(reverse("public_item", args=[shelf.public_token, watch.pk])).text
    assert "40 mm" in page and "SN-778" not in page and "Uncle Bo" not in page


def test_an_insurer_reads_which_piece_it_is(robin, make):
    make("jewelry", {"title": "Ring", "data": {
        "format": "Ring", "metals": ["18k gold"], "stones": ["Diamond", "sapphire"], "serial_number": "SN-778",
        "markings": "750", "weight": 4,
    }})  # fmt: skip
    make("books", {"title": "Dune", "data": {"subjects": ["Deserts"], "format": "Paperback"}})
    page = robin.get(reverse("report")).text
    assert "Ring, 18k gold, Diamond, sapphire, 750, SN-778" in page
    assert "Paperback" in page and "Deserts" not in page


def test_a_list_of_art_is_recognised():
    headings = ["Title", "Artist", "Medium", "Dimensions", "Subject"]
    found = ["title", "maker", "data.medium", "data.size", "data.shows"]
    assert guess(headings, "art") == dict(zip(headings, found, strict=True))


def test_they_stand_with_their_front_to_the_room(make):
    for slug in ("art", "jewelry", "furniture"):
        _, (thing,) = make(slug, {"title": "One"})
        assert looks.of(thing).flat


def test_the_end_of_a_warranty_is_shown_in_words(robin, make):
    dates = ("2030-05-01", "May 2031")  # the second as a list had it
    shelf, (sofa, desk) = make("furniture", *[{"title": "One", "data": {"warranty": when}} for when in dates])
    assert [thing.details[0]["value"] for thing in (sofa, desk)] == ["1 May 2030", "May 2031"]
    assert "1 May 2030" in robin.get(reverse("item", args=[sofa.pk])).text
    assert 'value="2030-05-01"' in robin.get(reverse("item_edit", args=[sofa.pk])).text
