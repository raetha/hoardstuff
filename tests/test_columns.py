"""The List view: the columns each type has, and what they must not tell."""

import re

import pytest
from django.urls import reverse

from hoardstuff.inventory.models import Collection, CollectionType, Item, PersonalType
from hoardstuff.lists.keeping import Lists, put

STATE = {"key": "state", "label": "State", "kind": "choice", "options": ["Sealed", "Built"], "column": True}


def _table(client, address, **more):
    """The headings, and the texts of each row, by title."""
    page = client.get(address, {"view": "list", **more}).text

    def texts(row, tag):
        return [
            re.sub(r"<[^>]*>", "", cell).strip() for cell in re.findall(rf"<(?:{tag})\b.*?</(?:{tag})>", row, re.DOTALL)
        ]

    head, body = page.split("<thead>")[1].split("</table>")[0].split("<tbody>")
    rows = [texts(row, "th|td") for row in body.split("<tr>")[1:]]
    return texts(head, "th")[1:], {row[1]: row[1:] for row in rows}


def _add(shelf, title, **more):
    return Item.objects.create(collection=shelf, title=title, added_by=shelf.owner, **more)


def _shelf(owner, slug):
    return Collection.objects.create(owner=owner, name=slug, type=CollectionType.objects.get(slug=slug))


@pytest.fixture
def kits(people):
    """Alex's own type, with a private field that comes before the one everyone sees."""
    kind = CollectionType.objects.create(
        slug="kits", name="Kits", noun="kit", maker_label="Brand", created_by=people["alex"],
        fields=[
            {"key": "fate", "label": "Fate", "kind": "choice", "options": ["Sell", "Keep"], "column": True,
             "private": True},
            STATE,
            {"key": "pieces", "label": "Pieces", "kind": "number", "column": True},
            {"key": "colour", "label": "Colour", "kind": "text"},
        ],
    )  # fmt: skip
    shelf = Collection.objects.create(owner=people["alex"], name="Kits", type=kind, public_token="open")
    _add(shelf, "Saturn V", data={"fate": "Sell", "state": "Built", "pieces": 1969, "colour": "White"})
    return shelf


def test_each_type_has_its_own(client, people):
    client.force_login(people["alex"])
    games, films = _shelf(people["alex"], "board-games"), _shelf(people["alex"], "dvds")
    _add(games, "Azul", maker="Michael Kiesling", year=2017,
         data={"min_players": 2, "max_players": 4, "minutes": 45, "complexity": "1.8"})  # fmt: skip
    _add(games, "Chess", data={"min_players": 2, "max_players": 2})
    _add(games, "Bingo", data={"max_players": 90})
    _add(films, "Alien", series="Alien", series_number="1",
         data={"format": "DVD", "runtime": 117, "genre": ["Horror", "Drama", "Space", "Cats"]})  # fmt: skip

    heads, rows = _table(client, reverse("collection", args=[games.pk]))
    assert heads == ["Title", "Designer", "Year", "Players", "Playing time", "Complexity"]
    assert rows["Azul"] == ["Azul", "Michael Kiesling", "2017", "2–4", "45 min", "1.8"]
    assert rows["Chess"][3:] == ["2", "", ""]
    assert rows["Bingo"][3] == "Up to 90"

    heads, rows = _table(client, reverse("collection", args=[films.pk]))
    assert heads == ["Title", "Director", "Year", "Format", "Running time", "Genre", "Series"]
    assert rows["Alien"][3:] == ["DVD", "117 min", "Horror, Drama, Space, …", "Alien 1"]


def test_every_builtin_column_is_a_field_that_fits(db):
    for kind in CollectionType.objects.filter(builtin=True):
        shown = [field for field in kind.fields if field.get("column")]
        assert 3 <= len(shown) <= 5, kind
        keys = {field["key"] for field in kind.fields}
        assert all(field["kind"] != "long" and field.get("upto") in {None, *keys} for field in shown)


def test_the_headings_sort(client, people):
    client.force_login(people["alex"])
    books = _shelf(people["alex"], "books")
    _add(books, "Mort", year=1987, series="Discworld", data={"format": "Paperback"})
    _add(books, "Eric", year=1990, series="Discworld", data={"format": "Paperback"})
    address = reverse("collection", args=[books.pk])
    page = client.get(address, {"view": "list", "only": "Paperback"})
    year = next(head for head in page.context["headings"] if head["sort"] == "year")
    assert "only=Paperback" in year["href"]
    page = client.get(address + year["href"])
    assert [item.title for item in page.context["page"]] == ["Mort", "Eric"]
    assert page.text.count("aria-sort") == 1
    # One series has an order of its own.
    assert "data-sort" not in client.get(address, {"view": "list", "series": "discworld"}).text


@pytest.mark.parametrize("role", ["viewer", "member", "manager"])
def test_private_fields_stay_private(client, people, kits, role):
    kits.memberships.create(user=people["sam"], role=role)
    client.force_login(people["sam"])
    address = reverse("collection", args=[kits.pk])
    heads, rows = _table(client, address)
    assert heads[3:] == ["Fate"] * (role == "manager") + ["State", "Pieces", "Whose"][: 2 + (role != "viewer")]
    assert ("Sell" in rows["Saturn V"]) == (role == "manager")
    # Nor can they be filtered by, which would tell just as well.
    page = client.get(address, {"only": "Sell"})
    assert page.context["field"]["key"] == "state" and page.context["only"] == ""


def test_a_public_page_leaves_out_private_and_added_fields(client, people, kits):
    added = {"key": "my-worth", "label": "Worth", "kind": "text", "column": True}
    PersonalType.objects.create(user=people["alex"], type=kits.type, fields=[added])
    _add(kits, "Orchid", data={"my-worth": "Fortune", "fate": "Keep"})
    address = reverse("public", args=["open"])
    heads, rows = _table(client, address)
    assert heads == ["Title", "Brand", "Year", "State", "Pieces"]
    assert rows["Orchid"] == ["Orchid", "", "", "", ""]
    assert client.get(address, {"only": "Sell"}).context["only"] == ""
    client.force_login(people["alex"])
    heads, rows = _table(client, reverse("collection", args=[kits.pk]))
    assert heads[3:] == ["Fate", "State", "Pieces", "Worth"] and rows["Orchid"][-1] == "Fortune"


def test_lists_of_one_type_have_its_columns(client, people, kits):
    alex, sam = people["alex"], people["sam"]
    best = Lists(alex).named("Best")
    best.public_token = "best"
    best.save()
    best.memberships.create(user=sam)
    put(best, kits.items.values_list("pk", flat=True))
    client.force_login(alex)
    assert _table(client, best.href)[0] == [
        "Title",
        "Brand",
        "Year",
        "Fate",
        "State",
        "Pieces",
        "Collection",
        "Take out",
    ]
    # Sam can't open the collection, then only look at it.
    client.force_login(sam)
    for may_open in (False, True):
        if may_open:
            kits.memberships.create(user=sam, role="viewer")
        heads, rows = _table(client, best.href)
        assert heads == ["Title", "Brand", "Year", "State", "Pieces"] and "Sell" not in rows["Saturn V"]
    client.logout()
    assert _table(client, reverse("public_list", args=["best"]))[0] == ["Title", "Brand", "Year", "State", "Pieces"]

    films = _shelf(alex, "dvds")
    put(best, [_add(films, "Alien", data={"format": "DVD"}).pk])
    heads, rows = _table(client, reverse("public_list", args=["best"]))
    assert heads == ["Title", "Made by", "Year", "Type"]
    assert rows["Saturn V"][3] == "Kits, Built" and rows["Alien"][3] == "DVDs &amp; Blu-rays, DVD"
    assert "Format" in _table(client, reverse("public_list", args=["best"]), type="dvds")[0]


def test_people_choose_the_columns_of_their_types(client, people):
    client.force_login(people["alex"])
    client.post(reverse("type_new"), {
        "name": "Postcards", "noun": "postcard", "shape": "box", "lookup": "none",
        "field_key": ["", "", ""], "field_label": ["Country", "Perforation", "Story"],
        "field_kind": ["text", "number", "long"], "field_options": ["", "", ""], "field_private": ["", "", ""],
        "field_column": ["1", "", "1"],
    })  # fmt: skip
    kind = CollectionType.objects.get(name="Postcards")
    assert [field["label"] for field in kind.fields if field.get("column")] == ["Country"]
    page = client.get(reverse("type_edit", args=[kind.pk])).text
    assert page.count('<option value="" selected>Left out') == 2
