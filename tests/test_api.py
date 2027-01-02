"""HoardStuff for other programs: a program sees what the person whose token it has sees, and nothing else."""

import json
import re
from copy import deepcopy
from datetime import date, timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from jsonschema import Draft202012Validator
from PIL import Image

from hoardstuff import siteconfig
from hoardstuff.api import describing, doors, shapes, tokens
from hoardstuff.api.models import Token
from hoardstuff.inventory import additions, covers, places
from hoardstuff.inventory.models import Collection, CollectionType, Item, PersonalType
from hoardstuff.lending.models import Loan
from hoardstuff.lists.keeping import Lists, put


def _strict(shape):
    """The same shape, that fits nothing which it doesn't name: an answer shouldn't say what isn't described."""
    if isinstance(shape, list):
        return [_strict(one) for one in shape]
    if not isinstance(shape, dict):
        return shape
    found = {name: _strict(one) for name, one in shape.items()}
    if isinstance(found.get("properties"), dict) and "required" in found:
        found["additionalProperties"] = False
    return found


SCHEMAS = {"components": {"schemas": _strict(deepcopy(shapes.NAMED))}}


def _check(shape, found) -> None:
    Draft202012Validator(_strict(deepcopy(shape)) | SCHEMAS).validate(found)


class Program:
    """Something that isn't a browser, with a token of someone."""

    def __init__(self, user, **more):
        text = f"hoard_{user.username}{len(more)}{Token.objects.count()}"
        self.token = Token.objects.create(user=user, name="A script", digest=tokens._digest(text), **more)
        self.headers, self.browser = {"Authorization": f"Bearer {text}"}, Client()

    def get(self, address: str, *, status: int = 200, **more):
        address = address if address.startswith("/api/") else f"/api/v1/{address}"
        answer = self.browser.get(address, headers=self.headers | more)
        assert answer.status_code == status, answer.content
        found = answer.json()
        if status != 200:
            _check(shapes.PROBLEM, found)
            return found
        _check(_door_of(address).gives, found)
        return found

    def send(self, method: str, address: str, sent=None, *, status: int = 200, form=False, **more):
        """Asks for a change, and holds the answer against what the description says of it."""
        address = f"/api/v1/{address}"
        body = {} if sent is None else {"data": sent} if form else {"data": sent, "content_type": "application/json"}
        answer = getattr(self.browser, method.lower())(address, headers=self.headers | more, **body)
        assert answer.status_code == status, answer.content
        _check(_door_of(address, method).gives if status < 400 else shapes.PROBLEM, found := answer.json())
        return found


def _door_of(address: str, method: str = "GET"):
    asked = address.removeprefix("/api/v1/").partition("?")[0]
    for pattern, found in doors.DOORS.items():
        fits = re.sub(r"<(\w+):\w+>", lambda one: r"\d+" if one[1] == "int" else "[^/]+", pattern)
        if re.fullmatch(fits, asked):
            return found[method]
    raise AssertionError(address)


@pytest.fixture
def program(people):
    return Program(people["robin"])


@pytest.fixture
def full(shelf, book, people):
    """Robin's book with everything that only some may know, shared with Sam."""
    PersonalType.objects.create(
        user=people["robin"], type=shelf.type,
        fields=[
            {"key": "my-worth", "label": "Insured for", "kind": "text", "private": True},
            {"key": "my-gift", "label": "Gift from", "kind": "text"},
        ],
    )  # fmt: skip
    book = Item.objects.get(pk=book.pk)
    book.data |= {"my-worth": "Fortune", "my-gift": "Grandma"}
    book.price, book.value, book.store, book.notes = 47, 90, "Blackwell's", "Hidden drawer"
    book.acquired_on, book.place = date(2024, 5, 1), places.from_text("Attic > Trunk", people["robin"])
    book.save()
    book.tags.create(code="secret-tag")
    covers.choose(book, covers.add(book, Image.new("RGB", (60, 90)), by=people["robin"], caption="Front"))
    Loan.objects.create(item=book, name="Kim", lent_on=date(2025, 1, 2), note="Bring it back!")
    put(Lists(people["robin"]).named("Comfort reads"), [book.pk])
    book.personal.create(user=people["robin"], status="read", rating=4.5, review="Lovely")
    shelf.memberships.create(user=people["sam"], role="viewer")
    return book


# ---- getting in


def test_without_a_token_nothing_opens(client, people, book):
    for address in ("", "items", f"items/{book.pk}", "summary"):
        answer = client.get(f"/api/v1/{address}")
        assert (answer.status_code, answer["WWW-Authenticate"]) == (401, "Bearer")
        assert answer.json()["code"] == "no_token"


def test_being_signed_in_in_a_browser_counts_for_nothing(robin, book):
    assert robin.get(f"/api/v1/items/{book.pk}").status_code == 401


def test_a_token_opens_no_page(program, book):
    """It isn't a way to sign in: only the API knows it."""
    answer = program.browser.get(reverse("item", args=[book.pk]), headers=program.headers)
    assert answer.status_code == 302 and "/login/" in answer["Location"]


@pytest.mark.parametrize("sent", ["Bearer nonsense", "Bearer hoard_", "Basic hoard_x", "Bearer " + "hoard_" * 99, "x"])
def test_a_wrong_token(client, people, sent):
    assert client.get("/api/v1/", headers={"Authorization": sent}).status_code == 401


def test_a_token_in_the_address_is_not_read(program):
    text = program.headers["Authorization"].removeprefix("Bearer ")
    assert Client().get(f"/api/v1/?token={text}&access_token={text}").status_code == 401


def test_a_token_ends(program, people):
    program.get("")
    Token.objects.update(ends_on=timezone.localdate())
    program.get("")
    Token.objects.update(ends_on=timezone.localdate() - timedelta(days=1))
    program.get("", status=401)


def test_it_ends_with_the_account(program, people):
    people["robin"].is_active = False
    people["robin"].save()
    program.get("", status=401)


def test_a_server_that_wants_two_steps(program, people):
    siteconfig.save("require_two_step", "everyone")
    assert program.get("", status=403)["code"] == "two_step_needed"


def test_it_says_when_it_was_used(program):
    program.get("")
    token = Token.objects.get()
    assert token.last_used and token.address == "127.0.0.1"


def test_making_one(robin, people, outbox):
    answer = robin.post(reverse("token_new"), {"name": "Home Assistant", "changes": "", "days": 365})
    text = re.search(r"hoard_[\w-]{43}", answer.text)[0]
    assert answer["Cache-Control"] == "no-store"
    token = Token.objects.get()
    assert text not in token.digest and not token.changes and token.ends_on
    assert "Home Assistant" in outbox[0].body
    assert robin.get("/api/v1/").status_code == 401
    assert Client().get("/api/v1/", headers={"Authorization": f"Bearer {text}"}).status_code == 200
    page = robin.get(reverse("account")).text
    assert "Home Assistant" in page and text not in page
    robin.post(reverse("token_remove", args=[token.pk]))
    assert Client().get("/api/v1/", headers={"Authorization": f"Bearer {text}"}).status_code == 401


def test_making_one_asks_who_it_is_first(robin):
    session = robin.session
    session["confirmed_at"] = 0
    session.save()
    answer = robin.post(reverse("token_new"), {"name": "Mine", "changes": "yes", "days": 0})
    assert answer.status_code == 302 and not Token.objects.exists()


def test_nobody_removes_the_token_of_someone_else(client, program, people):
    client.force_login(people["sam"])
    assert client.post(reverse("token_remove", args=[program.token.pk])).status_code == 404


# ---- what it says


def test_the_server(program):
    first = program.get("")
    assert first["you"]["name"] == "Robin" and not first["may_change"]
    assert program.get("")["server"] == first["server"]


def test_a_thing_with_all_of_it(program, full):
    found = program.get(f"items/{full.pk}")
    assert (found["price"], found["value"], found["worth"]["amount"]) == (47, 90, 90)
    assert found["details"]["my-worth"] == "Fortune"
    assert found["place"]["path"] == ["Attic", "Trunk"] and found["tags"] == ["secret-tag"]
    assert found["lent"]["loans"][0]["to"] == "Kim"
    assert found["yours"]["rating"] == 4.5 and found["yours"]["lists"][0]["name"] == "Comfort reads"
    picture = found["pictures"][0]
    answer = program.browser.get(picture["small"], headers=program.headers)
    assert answer.status_code == 200 and answer["Content-Type"] == "image/jpeg"
    assert program.browser.get(picture["small"]).status_code == 401
    assert program.get("items")["items"] == [found] == program.get(f"items?ids={full.pk}")["items"]


SECRETS = ("47", "90", "Blackwell", "Hidden drawer", "2024-05-01", "Fortune", "Attic", "Trunk", "secret-tag", "Kim",
           "Bring it back", "Comfort reads", "Lovely")  # fmt: skip


@pytest.mark.parametrize(("role", "sees"), [("viewer", False), ("member", False), ("manager", True)])
def test_what_others_are_told(full, shelf, people, role, sees):
    shelf.memberships.update(role=role)
    sam = Program(people["sam"])
    for address in (f"items/{full.pk}", "items", f"items?ids={full.pk}", "items/filters", "summary", "places",
                    f"collections/{shelf.pk}", f"collections/{shelf.pk}/bundles"):  # fmt: skip
        said = json.dumps(sam.get(address))
        # The size and numbers of a picture could spell one of the short ones.
        told = [secret for secret in SECRETS if not secret.isdecimal() and secret in said]
        # Places, lists and what someone made of a thing stay theirs, whoever manages the collection.
        never = {"Attic", "Trunk", "Comfort reads", "Lovely", "Bring it back"}
        assert not never & set(told), address
        assert sees or not told, address
    found = sam.get(f"items/{full.pk}")
    assert found["withheld"] is not sees and found["details"]["my-gift"] == "Grandma"
    assert ("price" in found, "tags" in found, "worth" in found) == (sees,) * 3
    assert found["lent"]["copies"] == 1 and bool(found["lent"]["loans"]) is sees
    assert sam.get("summary")["worth"] == (90 if sees else 0)


def test_what_is_not_shared_does_not_exist(full, shelf, people):
    alex = Program(people["alex"])  # an administrator, who sees no more than anyone else
    assert alex.get("collections")["collections"] == [] == alex.get("items")["items"]
    assert alex.get(f"items?ids={full.pk}")["items"] == []
    for address in (f"items/{full.pk}", f"collections/{shelf.pk}", f"collections/{shelf.pk}/versions",
                    f"collections/{shelf.pk}/bundles", f"items/{full.pk}/pictures/{full.cover}"):  # fmt: skip
        assert alex.get(address, status=404)["code"] == "not_found"


def test_search_does_not_tell_either(full, people):
    sam = Program(people["sam"])
    for asked in ("q=blackwell", "q=fortune", "q=attic", "store=blackwell-s", "from.price=1", "from.worth=1"):
        assert sam.get(f"items?{asked}")["total"] == 0, asked


# ---- finding


def test_filters_lead_to_what_they_say(program, shelf, book):
    for title, maker, pages in (("Emma", "Jane Austen", 400), ("Persuasion", "Jane Austen", 250)):
        Item.objects.create(collection=shelf, title=title, maker=maker, year=1815, data={"pages": pages})
    found = program.get("items/filters")
    assert found["total"] == 3
    makers = next(one for one in found["filters"] if one["name"] == "maker")
    austen = next(value for value in makers["values"] if value["label"] == "Jane Austen")
    assert austen["things"] == 2 == program.get(f"items?maker={austen['value']}")["total"]
    assert "details.pages" in [one["name"] for one in found["ranges"]]
    assert [one["title"] for one in program.get("items?from.details.pages=300&q=austen")["items"]] == ["Emma"]
    assert program.get(f"items?collection={shelf.pk}&type=books")["total"] == 3


def test_pages_follow_each_other(program, shelf):
    for n in range(5):
        Item.objects.create(collection=shelf, title=f"Part {n}")
    titles, address = [], "items?per_page=2&sort=title"
    while address:
        found = program.get(address)
        titles += [one["title"] for one in found["items"]]
        address = found["next"]
    assert titles == [f"Part {n}" for n in range(5)]
    assert program.get("items?page=99")["items"] == []


@pytest.mark.parametrize(
    "asked",
    ["colour=red", "in=1", "data.pages=1", "from.pages=1", "from.year=soon", "sort=best", "page=0", "page=x",
     "per_page=5000", "ids=1,x", "ids=", "ids=1&q=x", "ids=" + "9" * 40, "ids=" + ",".join(["1"] * 201)],
)  # fmt: skip
def test_what_cannot_be_asked(program, book, asked):
    """A filter that is quietly left out would give a program everything instead of nothing."""
    assert program.get(f"items?{asked}", status=400)["fields"]


# ---- keeping a copy


def test_versions_say_what_changed(program, full, shelf, people):
    address = f"collections/{shelf.pk}/versions"
    other = Item.objects.create(collection=shelf, title="Emma")
    first = program.get(address)["versions"]
    assert first[str(full.pk)] == program.get(f"items/{full.pk}")["version"]
    assert first == program.get(address, **{"Accept-Language": "de"})["versions"]

    Item.objects.filter(pk=full.pk).update(title="There and back again")  # without the date of a change
    later = program.get(address)["versions"]
    assert later[str(full.pk)] != first[str(full.pk)] and later[str(other.pk)] == first[str(other.pk)]

    other.delete()
    assert set(program.get(address)["versions"]) == {str(full.pk)}


def test_a_copy_learns_that_it_may_know_less(full, shelf, people):
    shelf.memberships.update(role="manager")
    sam = Program(people["sam"])
    address = f"collections/{shelf.pk}/versions"
    before = sam.get(address)["versions"]
    shelf.memberships.update(role="viewer")
    assert sam.get(address)["versions"] != before
    shelf.memberships.all().delete()
    sam.get(address, status=404)


def test_nothing_new_is_a_short_answer(program, full, shelf):
    address = f"/api/v1/collections/{shelf.pk}/versions"
    first = program.browser.get(address, headers=program.headers)
    again = program.browser.get(address, headers=program.headers | {"If-None-Match": first["ETag"]})
    assert (again.status_code, again.content) == (304, b"")
    assert Client().get(address, headers={"If-None-Match": first["ETag"]}).status_code == 401


# ---- any type


def test_a_type_that_nobody_knew(program, people):
    kind = CollectionType.objects.create(
        slug="kites-x", name="Kites", noun="kite", created_by=people["robin"],
        fields=[
            {"key": "span", "label": "Span", "kind": "number", "unit": "cm"},
            {"key": "tail", "label": "Tail", "kind": "choice", "options": ["Long", "None"]},
        ],
    )  # fmt: skip
    shelf = Collection.objects.create(owner=people["robin"], name="Kites", type=kind)
    kite = Item.objects.create(collection=shelf, title="Red one", data={"span": 120, "tail": "Long", "old": "x"})
    fields = {one["name"]: one for one in program.get(f"collections/{shelf.pk}")["fields"]}
    assert fields["details.span"]["unit"]["value"] == "cm"
    assert [one["value"] for one in fields["details.tail"]["options"]] == ["Long", "None"]
    assert program.get(f"items/{kite.pk}")["details"] == {"span": 120, "tail": "Long"}
    assert program.get("types/kites-x")["fields"] and not program.get("types/kites-x")["built_in"]
    program.get("types/nothing", status=404)


def test_every_built_in_type(program):
    found = {one["key"]: one for one in program.get("types")["types"]}
    books = found["books"]
    assert {"value": "read", "label": "Read"} in books["statuses"]
    assert {"value": "Hardcover", "label": "Hardcover"} in next(
        one for one in books["fields"] if one["name"] == "details.format"
    )["options"]


def test_an_expansion_names_its_game(program, people):
    shelf = Collection.objects.create(
        owner=people["robin"], name="Games", type=CollectionType.objects.get(slug="board-games")
    )
    game = Item.objects.create(collection=shelf, title="Catan")
    more = Item.objects.create(collection=shelf, title="Seafarers")
    additions.join(more, game)
    assert program.get(f"items/{more.pk}")["goes_with"] == [game.pk]


def test_decks_are_there_without_their_plugin_doing_anything(program, people):
    from hoardstuff.bundles import keeping
    from hoardstuff.bundles.kinds import named

    shelf = Collection.objects.create(
        owner=people["robin"], name="Cards", type=CollectionType.objects.get(slug="card-games")
    )
    card = Item.objects.create(collection=shelf, title="Forest", copies=4)
    deck = keeping.start(named("decks", "deck"), shelf, "Goblins", {}, owner=people["robin"])
    deck.inside.create(item=card, count=3)
    told = program.get(f"collections/{shelf.pk}/bundles")["bundles"][0]
    assert (told["name"], told["things"]) == ("Goblins", [{"item": card.pk, "part": "", "count": 3}])
    assert program.get(f"items/{card.pk}")["held_in"][0]["bundle"] == deck.pk


def test_places_count_only_what_one_can_see(program, full, people):
    attic, trunk = program.get("places")["places"]
    assert (attic["things"], trunk["things"], trunk["inside"]) == (1, 1, attic["id"])


# ---- the description


def test_the_description_is_openapi(client, people):
    found = client.get("/api/v1/openapi.json").json()
    assert found["openapi"] == "3.1.0" and len(found["paths"]) == len(doors.DOORS)
    names = [work["operationId"] for path in found["paths"].values() for work in path.values()]
    assert len(names) == len(set(names))
    for shape in found["components"]["schemas"].values():
        Draft202012Validator.check_schema(shape)
    assert {tag for path in found["paths"].values() for work in path.values() for tag in work["tags"]} <= set(
        describing.GROUPS
    )


def test_an_address_that_is_not_there(program):
    answer = program.browser.get("/api/v1/nothing/here", headers=program.headers)
    assert (answer.status_code, answer.json()["code"]) == (404, "no_such_address")
    assert program.browser.post("/api/v1/items", headers=program.headers).status_code == 405


def test_a_new_server_says_that_it_is_not_ready(client, db):
    assert client.get("/api/v1/").status_code == 503


def test_many_things_take_few_questions(program, shelf, django_assert_max_num_queries):
    for n in range(40):
        Item.objects.create(collection=shelf, title=f"Part {n}")
    program.get("items?per_page=1")
    with django_assert_max_num_queries(45):
        assert len(program.get("items")["items"]) == 40
