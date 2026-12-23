"""What was paid and noted is for a thing's owner and the collection's managers, wherever it could show."""

from datetime import date

import pytest
from django.urls import reverse

from hoardstuff.inventory import private
from hoardstuff.inventory.models import Collection, CollectionType, Item, PersonalType


@pytest.fixture
def told(shelf, book, people):
    """Robin's book with everything private filled in, shared with Sam."""
    PersonalType.objects.create(
        user=people["robin"], type=shelf.type,
        fields=[
            {"key": "my-worth", "label": "Insured for", "kind": "text", "private": True},
            {"key": "my-gift", "label": "Gift from", "kind": "text"},
        ],
    )  # fmt: skip
    book = Item.objects.get(pk=book.pk)  # its collection remembers which fields it had
    book.data |= {"my-worth": "Fortune", "my-gift": "Grandma"}
    book.price, book.store, book.notes = 47, "Blackwell's", "Hidden drawer"
    book.acquired_on = date(2024, 5, 1)
    book.save()
    shelf.memberships.create(user=people["sam"], role="member")
    return book


# Not only the digits: those can be in the numbers and tokens of any page.
SECRETS = ("$47", "Blackwell", "Hidden drawer", "May 2024", "Fortune")


def _role(shelf, role):
    shelf.memberships.update(role=role)


@pytest.mark.parametrize(("role", "sees"), [("viewer", False), ("member", False), ("manager", True)])
def test_on_its_page(client, told, shelf, people, role, sees):
    _role(shelf, role)
    client.force_login(people["sam"])
    page = client.get(reverse("item", args=[told.pk])).text.replace("&#x27;", "'")
    assert "Grandma" in page
    assert [secret in page.partition('class="facts"')[2] for secret in SECRETS] == [sees] * len(SECRETS)


@pytest.mark.parametrize("role", ["member", "manager"])
@pytest.mark.parametrize("query", ["blackwell", "drawer", "fortune", "hobbit drawer"])
def test_search_does_not_tell(client, told, shelf, people, role, query):
    _role(shelf, role)
    client.force_login(people["sam"])
    addresses = [reverse("search"), reverse("collection", args=[shelf.pk])]
    href = reverse("item", args=[told.pk])
    assert [href in client.get(address, {"q": query}).text for address in addresses] == [role == "manager"] * 2
    assert all(href in client.get(address, {"q": "hobbit grandma"}).text for address in addresses)


def test_narrowing_and_sorting_do_not_tell(client, told, shelf, people):
    client.force_login(people["sam"])
    href, search = reverse("item", args=[told.pk]), reverse("search")
    page = client.get(search).text
    assert href in page and "Blackwell" not in page
    for asked in ({"from.price": 1}, {"got": 2024}, {"from.got": "2020-01-01"}, {"store": "blackwells"}):
        assert href not in client.get(search, asked).text
        client.force_login(people["robin"])
        assert href in client.get(search, asked).text
        client.force_login(people["sam"])


def test_statistics_leave_it_out_in_a_family_too(client, told, shelf, people, family):
    family.people.create(user=people["robin"])
    client.force_login(people["sam"])
    page = client.get(reverse("statistics"), {"in": shelf.pk})
    assert page.context["paid"] == "$0" and "Blackwell" not in page.text


def test_shops_are_not_suggested(client, told, shelf, people):
    client.force_login(people["sam"])
    assert "Blackwell" not in client.get(reverse("item_new", args=[shelf.pk])).text
    client.force_login(people["robin"])
    assert "Blackwell" in client.get(reverse("item_new", args=[shelf.pk])).text


def test_what_is_everyones_is_open_to_who_adds(people, family):
    films = Collection.objects.create(
        owner=people["alex"], name="Films", type=CollectionType.objects.get(slug="dvds"), joint=True
    )
    share = films.memberships.create(user=people["sam"], role="member")
    ours = films.items.create(title="Alien", price=5)
    his = films.items.create(title="Heat", price=6, owner=people["alex"])
    for role, known in (("member", {ours}), ("viewer", set()), ("manager", {ours, his})):
        share.role = role
        share.save()
        fresh = Collection.objects.with_people().get(pk=films.pk)
        assert set(fresh.items.filter(private.known_to(people["sam"], [fresh]))) == known
        items = list(fresh.items.all())
        for item in items:
            item.collection = fresh
        assert {item for item in items if private.knows(item, people["sam"])} == known


def test_what_lacks_something_is_not_saved(told, people):
    item = Item.objects.get(pk=told.pk)
    private.withhold(people["sam"], item)
    with pytest.raises(ValueError, match="withheld"):
        item.save()


def test_making_a_field_private_later(client, told, shelf, people):
    client.force_login(people["robin"])
    client.post(reverse("type_fields", args=[shelf.type_id]), {
        "field_key": ["my-worth", "my-gift"], "field_label": ["Insured for", "Gift from"],
        "field_kind": ["text", "text"], "field_options": ["", ""], "field_private": ["", "1"],
    })  # fmt: skip
    client.force_login(people["sam"])
    href = reverse("item", args=[told.pk])
    assert href in client.get(reverse("search"), {"q": "fortune"}).text
    assert href not in client.get(reverse("search"), {"q": "grandma"}).text
    assert "Grandma" not in client.get(href).text


def test_a_types_private_field_is_not_public(client, people):
    kind = CollectionType.objects.create(
        slug="kits", name="Kits", noun="kit", created_by=people["robin"],
        fields=[{"key": "worth", "label": "Worth", "kind": "text", "private": True}],
    )  # fmt: skip
    kits = Collection.objects.create(owner=people["robin"], name="Kits", type=kind, public_token="open")
    kit = kits.items.create(title="Castle", data={"worth": "Fortune"})
    assert "Fortune" not in client.get(reverse("public_item", args=["open", kit.pk])).text


def test_values_of_a_field_that_is_not_there_are_not_found(client, told, shelf, people):
    told.data |= {"my-elsewhere": "Leftover"}
    told.save()
    client.force_login(people["robin"])
    assert reverse("item", args=[told.pk]) not in client.get(reverse("search"), {"q": "leftover"}).text


@pytest.fixture
def kits(people):
    """Robin's kits, of a type whose choices are private, with a public link."""
    kind = CollectionType.objects.create(
        slug="kits", name="Kits", noun="kit", created_by=people["robin"],
        fields=[
            {"key": "edition", "label": "Edition", "kind": "text", "private": True},
            {"key": "state", "label": "State", "kind": "choice", "options": ["Stolen", "Bought"], "private": True},
        ],
    )  # fmt: skip
    kits = Collection.objects.create(owner=people["robin"], name="Kits", type=kind, public_token="open")
    for title in ("Castle", "Castle"):
        kits.items.create(title=title, maker="Brix", data={"state": "Stolen", "edition": "Forged"})
    return kits


def test_a_private_choice_is_not_offered_or_shown(client, kits, people):
    kits.memberships.create(user=people["sam"], role="member")
    kit = kits.items.first()
    public, own = reverse("public", args=["open"]), reverse("collection", args=[kits.pk])
    item = reverse("item", args=[kit.pk])
    addresses = [public, own, item, reverse("public_item", args=["open", kit.pk])]
    addresses += [f"{start}?view={view}" for start in (public, own) for view in ("list", "editions", "covers")]
    client.force_login(people["sam"])
    for address in addresses:
        page = client.get(address).text
        assert "Castle" in page and "Stolen" not in page and "Forged" not in page, address
    for start in (public, own):  # nor can it be found out by trying
        assert client.get(start, {"only": "Bought"}).context["page"].paginator.count == 2
