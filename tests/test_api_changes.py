"""Programs that change things: what may be changed, by whom, and what happens when someone else did too."""

import json
import re
import uuid
from datetime import date, timedelta
from io import BytesIO

import pytest
from django.utils import timezone
from PIL import Image

from hoardstuff.api import doors, once, shapes
from hoardstuff.api.models import Answered
from hoardstuff.groups.models import Group
from hoardstuff.inventory import places
from hoardstuff.inventory.models import Action, Item, Place

from .test_api import Program

pytestmark = pytest.mark.django_db


@pytest.fixture
def program(people):
    return Program(people["robin"], changes=True)


@pytest.fixture
def sams(people):
    return Program(people["sam"], changes=True)


def now(thing):
    return Item.everything.get(pk=thing.pk)


def picture() -> BytesIO:
    file = BytesIO()
    Image.new("RGB", (60, 90), "teal").save(file, "PNG")
    file.seek(0)
    file.name = "front.png"
    return file


# ---- who may


def test_a_token_for_looking_changes_nothing(people, book):
    looks = Program(people["robin"])
    for address, found in doors.DOORS.items():
        for method in found.keys() - {"GET"}:
            address = re.sub(r"<int:\w+>", str(book.pk), address).replace("<str:name>", "x")
            assert looks.send(method, address, status=403)["code"] == "only_looks"


def test_others_get_as_far_as_on_the_pages(sams, book, shelf, people):
    sams.send("PATCH", f"items/{book.pk}", {"title": "Mine"}, status=404)
    shelf.memberships.create(user=people["sam"], role="viewer")
    for method, rest, sent in (
        ("PATCH", "", {"title": "Mine"}),
        ("DELETE", "", None),
        ("POST", "/move", {"collection": shelf.pk}),
        ("POST", "/remove", {"why": "sold"}),
        ("PATCH", "/pictures/x", {"cover": True}),
    ):
        sams.send(method, f"items/{book.pk}{rest}", sent, status=403)
    sams.send("POST", f"collections/{shelf.pk}/items", {"title": "Mine"}, status=403)
    assert now(book).title == book.title and not now(book).binned_at


def test_nothing_about_accounts_or_sharing_can_be_changed():
    parts = {part for address in doors.DOORS for part in address.split("/")}
    assert not parts & {"account", "users", "members", "memberships", "families", "settings", "tokens", "sharing"}


# ---- adding


def test_adding_a_thing(program, shelf, people):
    place = places.from_text("Study > Shelf 2", people["robin"])
    sent = {
        "title": "Dune", "maker": "Frank Herbert", "year": 1965, "price": 12.5, "place": place.pk, "signed": True,
        "details": {"pages": 412, "format": "Paperback", "subjects": ["Science fiction", "Doe, a deer"]},
    }  # fmt: skip
    found = program.send("POST", f"collections/{shelf.pk}/items", sent, status=201)
    item = found["item"]
    assert (item["title"], item["price"], item["owner"]["name"]) == ("Dune", 12.5, str(people["robin"]))
    assert item["details"] == sent["details"] and item["place"]["path"] == ["Study", "Shelf 2"] and item["signed"]
    assert program.get(f"items/{item['id']}") == item
    program.send("POST", f"changes/{found['change']}/undo")
    program.get(f"items/{item['id']}", status=404)


@pytest.mark.parametrize(
    ("sent", "part"),
    [
        ({}, "title"),
        ({"title": ""}, "title"),
        ({"title": "Dune", "colour": "red"}, "colour"),
        ({"title": "Dune", "year": "1965"}, "year"),
        ({"title": "Dune", "year": True}, "year"),
        ({"title": "Dune", "year": 10**30}, "year"),
        ({"title": "Dune", "copies": 10**30}, "copies"),
        ({"title": "Dune", "copies": -1}, "copies"),
        ({"title": "Dune", "price": 1e300}, "price"),
        ({"title": "Dune", "acquired_on": "yesterday"}, "acquired_on"),
        ({"title": "Dune", "condition": "chewed"}, "condition"),
        ({"title": "Dune", "place": 999}, "place"),
        ({"title": "Dune", "place": 10**30}, "place"),
        ({"title": "Dune", "owner": 999}, "owner"),
        ({"title": "Dune", "details": {"wheels": 4}}, "details.wheels"),
        ({"title": "Dune", "details": {"pages": "many"}}, "details.pages"),
        ({"title": "Dune", "details": {"format": "Papyrus"}}, "details.format"),
        ({"title": "Dune", "details": {"subjects": "Novel"}}, "details.subjects"),
        ({"title": "Dune", "details": {"subjects": [["Novel"]]}}, "details.subjects"),
    ],
)
def test_what_cannot_be_used_is_named(program, shelf, people, sent, part):
    shelf.memberships.create(user=people["sam"], role="member")
    found = program.send("POST", f"collections/{shelf.pk}/items", sent, status=422)
    assert list(found["fields"]) == [part] and not Item.objects.filter(title="Dune").exists()


@pytest.mark.parametrize("body", ["[]", "{", '"x"', "[" * 100_000, '{"title": "\\u0000"}', '{"price": NaN}'])
def test_what_is_no_json(program, shelf, body):
    found = program.send("POST", f"collections/{shelf.pk}/items", body, status=400)
    assert found["code"] == "unreadable"


def test_a_form_is_no_json(program, shelf):
    program.send("POST", f"collections/{shelf.pk}/items", {"title": "Dune"}, form=True, status=415)


def test_adding_to_a_box(program, shelf, book):
    found = program.send("POST", f"collections/{shelf.pk}/items", {"title": "Part 1", "box": book.pk}, status=201)
    assert found["item"]["box"] == {"id": book.pk, "title": book.title}
    sent = {"title": "Part 2", "box": found["item"]["id"]}
    program.send("POST", f"collections/{shelf.pk}/items", sent, status=404)
    program.send("POST", f"collections/{shelf.pk}/items", sent | {"box": 10**30}, status=404)


# ---- changing


def test_changing_only_what_is_sent(program, book):
    Item.objects.filter(pk=book.pk).update(price=30, notes="Hidden drawer", value=40, valued_on=date(2024, 1, 2))
    before = program.get(f"items/{book.pk}")
    found = program.send("PATCH", f"items/{book.pk}", {"year": 1938, "details": {"pages": 99}})
    after = before | {name: found["item"][name] for name in ("year", "details", "changed_at", "version")}
    assert found["item"] == after and after["year"] == 1938
    assert after["details"] == before["details"] | {"pages": 99}
    assert sorted(now(book).edited) == ["data.pages", "year"]
    program.send("PATCH", f"items/{book.pk}", {"year": None, "details": {"pages": None}})
    assert now(book).year is None and "pages" not in now(book).data


def test_a_list_keeps_its_commas(program, book):
    Item.objects.filter(pk=book.pk).update(data=book.data | {"subjects": ["Doe, a deer", "Novel"]})
    program.send("PATCH", f"items/{book.pk}", {"title": "Other"})
    assert now(book).data["subjects"] == ["Doe, a deer", "Novel"]


def test_a_value_gets_its_day(program, book):
    found = program.send("PATCH", f"items/{book.pk}", {"value": 20})["item"]
    assert found["valued_on"] == timezone.localdate().isoformat()
    found = program.send("PATCH", f"items/{book.pk}", {"valued_on": "2024-01-02"})["item"]
    assert (found["value"], found["valued_on"]) == (20, "2024-01-02")
    assert program.send("PATCH", f"items/{book.pk}", {"value": None})["item"]["valued_on"] is None


def test_what_someone_else_changed_meanwhile_stays(program, book):
    seen = program.get(f"items/{book.pk}")
    Item.objects.filter(pk=book.pk).update(title="Theirs", year=1900)
    sent = {"title": "Ours", "maker": "Me", "was": {"title": seen["title"], "maker": seen["maker"]}}
    found = program.send("PATCH", f"items/{book.pk}", sent, status=409)
    assert found["code"] == "changed_since" and found["now"] == {"title": "Theirs"}
    assert (now(book).title, now(book).maker) == ("Theirs", seen["maker"])
    # Something else that changed doesn't matter, and neither does the same change made twice.
    program.send("PATCH", f"items/{book.pk}", {"maker": "Me", "was": {"maker": seen["maker"]}})
    program.send("PATCH", f"items/{book.pk}", {"title": "Theirs", "was": {"title": seen["title"]}})
    sent = {"details": {"pages": 5}, "place": None, "was": {"details": {"pages": seen["details"].get("pages")}}}
    program.send("PATCH", f"items/{book.pk}", sent)


def test_a_place_that_is_not_theirs_to_see_stays(program, sams, book, shelf, people):
    place = places.from_text("Attic", people["robin"])
    Item.objects.filter(pk=book.pk).update(place=place)
    shelf.memberships.create(user=people["sam"], role="manager")
    sams.send("PATCH", f"items/{book.pk}", {"place": place.pk}, status=422)
    assert sams.send("PATCH", f"items/{book.pk}", {"title": "Other"})["item"]["place"] is None
    assert now(book).place == place


def test_giving_to_someone_else(program, sams, book, shelf, people):
    shelf.memberships.create(user=people["sam"], role="member")
    found = program.send("PATCH", f"items/{book.pk}", {"owner": people["sam"].pk})
    assert found["item"]["owner"]["id"] == people["sam"].pk
    sams.send("PATCH", f"items/{book.pk}", {"owner": people["robin"].pk}, status=422)


def test_moving(program, shelf, book, people):
    other = people["robin"].collections.create(name="Attic", type=shelf.type)
    program.send("POST", f"items/{book.pk}/move", {"collection": shelf.pk}, status=422)
    found = program.send("POST", f"items/{book.pk}/move", {"collection": other.pk})
    assert found["item"]["collection"] == other.pk
    program.send("POST", f"changes/{found['change']}/undo")
    assert now(book).collection_id == shelf.pk


def test_saying_where_something_of_the_family_is(program, sams, book, shelf, people):
    family = Group.objects.create(name="Home", kind=Group.Kind.FAMILY)
    for one in ("robin", "sam"):
        family.people.create(user=people[one])
    shelf.memberships.create(group=family, role="member")
    hall, mine = places.from_text("Hall", family), places.from_text("Den", people["sam"])
    can = sams.get(f"items/{book.pk}")["can"]
    assert can == {"change": False, "move": False, "place": True, "lend": False, "ask": True}
    found = sams.send("POST", f"items/{book.pk}/place", {"place": hall.pk})
    assert found["item"]["place"]["id"] == hall.pk
    sams.send("POST", f"items/{book.pk}/place", {"place": hall.pk}, status=422)
    sams.send("POST", f"items/{book.pk}/place", {"place": mine.pk}, status=403)
    sams.send("POST", f"items/{book.pk}/place", {"place": 10**30}, status=404)


# ---- removing


def test_to_the_bin_and_back(program, book):
    found = program.send("DELETE", f"items/{book.pk}")
    assert found["removed"] == book.pk and now(book).binned_at
    program.get(f"items/{book.pk}", status=404)
    program.send("DELETE", f"items/{book.pk}", status=404)
    program.send("POST", f"items/{book.pk}/put-back")
    program.get(f"items/{book.pk}")


def test_selling_some(program, book):
    Item.objects.filter(pk=book.pk).update(copies=3)
    sent = {"why": "sold", "copies": 2, "to": "Kim", "got": 15}
    found = program.send("POST", f"items/{book.pk}/remove", sent)
    gone = Item.everything.get(pk=found["removed"])
    assert (gone.pk != book.pk, gone.copies, gone.gone_for, gone.gone_on) == (True, 2, 15, timezone.localdate())
    assert now(book).copies == 1
    program.send("POST", f"items/{book.pk}/remove", {"why": "eaten"}, status=422)
    wrong = program.send("POST", f"items/{book.pk}/remove", {"why": "sold", "copies": 1}, status=422)
    assert wrong["fields"].keys() == {"copies"}  # there is only one


# ---- pictures


def test_pictures(program, book):
    first = program.send("POST", f"items/{book.pk}/pictures", {"picture": picture()}, form=True, status=201)
    sent = {"picture": picture(), "caption": "Back"}
    second = program.send("POST", f"items/{book.pk}/pictures", sent, form=True, status=201)
    shown = {one["name"]: one["cover"] for one in second["item"]["pictures"]}
    assert shown == {first["picture"]: True, second["picture"]: False}
    found = program.send("PATCH", f"items/{book.pk}/pictures/{second['picture']}", {"cover": True})
    assert {one["name"]: one["cover"] for one in found["item"]["pictures"]}[second["picture"]]
    found = program.send("DELETE", f"items/{book.pk}/pictures/{second['picture']}")
    assert [one["name"] for one in found["item"]["pictures"]] == [first["picture"]]
    program.send("DELETE", f"items/{book.pk}/pictures/{second['picture']}", status=404)


def test_what_is_no_picture(program, book):
    for sent in ({}, {"picture": BytesIO(b"not one")}, {"picture": "text"}):
        found = program.send("POST", f"items/{book.pk}/pictures", sent, form=True, status=422)
        assert list(found["fields"]) == ["picture"]


# ---- someone's own notes


def test_noting_for_oneself(program, sams, book, shelf, people):
    shelf.memberships.create(user=people["sam"], role="viewer")
    sent = {"status": "reading", "rating": 4.5, "started": "2026-12-01", "pages_read": 20}
    found = sams.send("PATCH", f"items/{book.pk}/yours", sent)["item"]["yours"]
    assert found["reads"] == [{"started": "2026-12-01"}] and (found["rating"], found["pages_read"]) == (4.5, 20)
    found = sams.send("PATCH", f"items/{book.pk}/yours", {"finished": "2026-12-20"})["item"]["yours"]
    assert found["reads"] == [{"started": "2026-12-01", "finished": "2026-12-20"}] and found["status"] == "read"
    assert found["review"] == "" and found["rating"] == 4.5
    found = sams.send("PATCH", f"items/{book.pk}/yours", {"seconds_heard": 125})["item"]["yours"]
    assert found["seconds_heard"] == 125
    sams.send("PATCH", f"items/{book.pk}/yours", {"rating": 3, "was": {"rating": 2}}, status=409)
    sams.send("PATCH", f"items/{book.pk}/yours", {"rating": 9}, status=422)
    assert not program.get(f"items/{book.pk}")["yours"]["status"]


# ---- places


def test_places(program, sams, book, people):
    study = program.send("POST", "places", {"name": "Study"}, status=201)["place"]
    shelf = program.send("POST", "places", {"name": "Shelf", "inside": study["id"]}, status=201)["place"]
    assert shelf["path"] == ["Study", "Shelf"] and shelf["family"] is None
    program.send("PATCH", f"items/{book.pk}", {"place": shelf["id"]})
    program.send("POST", "places", {"name": "study"}, status=422)
    found = program.send("PATCH", f"places/{study['id']}", {"inside": shelf["id"]}, status=422)
    assert list(found["fields"]) == ["inside"]
    found = program.send("PATCH", f"places/{shelf['id']}", {"note": "Left", "was": {"note": ""}})["place"]
    assert (found["name"], found["note"], found["inside"]) == ("Shelf", "Left", study["id"])
    sent = {"name": "Board", "was": {"name": "Plank"}}
    assert program.send("PATCH", f"places/{shelf['id']}", sent, status=409)["now"] == {"name": "Shelf"}
    sams.send("PATCH", f"places/{shelf['id']}", {"name": "Mine"}, status=404)
    sams.send("DELETE", f"places/{shelf['id']}", status=404)
    gone = program.send("DELETE", f"places/{shelf['id']}")
    program.send("POST", f"changes/{gone['change']}/undo")
    assert Place.objects.get(pk=shelf["id"]).note == "Left"
    program.send("DELETE", f"places/{shelf['id']}")
    assert now(book).place_id == study["id"]


# ---- asking twice


def test_asking_twice_makes_one(program, shelf):
    key = {"Idempotency-Key": str(uuid.uuid4())}
    sent = json.dumps({"title": "Dune"})
    first = program.send("POST", f"collections/{shelf.pk}/items", sent, status=201, **key)
    assert program.send("POST", f"collections/{shelf.pk}/items", sent, status=201, **key) == first
    assert Item.objects.filter(title="Dune").count() == 1
    other = program.send("POST", f"collections/{shelf.pk}/items", {"title": "Emma"}, status=422, **key)
    assert other["code"] == "wrong_key" and not Item.objects.filter(title="Emma").exists()


def test_what_went_wrong_can_be_asked_again(program, shelf):
    key = {"Idempotency-Key": "one"}
    program.send("POST", f"collections/{shelf.pk}/items", {"year": 1}, status=422, **key)
    program.send("POST", f"collections/{shelf.pk}/items", {"title": "Dune"}, status=201, **key)


def test_a_key_is_of_one_token(program, people, shelf):
    key = {"Idempotency-Key": "one"}
    again = Program(people["robin"], changes=True, both_steps=False)
    for one in (program, again):
        one.send("POST", f"collections/{shelf.pk}/items", {"title": "Dune"}, status=201, **key)
    assert Item.objects.filter(title="Dune").count() == 2
    for wrong in ("x" * 101, "é"):
        sent = {"title": "Dune"}
        program.send("POST", f"collections/{shelf.pk}/items", sent, status=422, **{"Idempotency-Key": wrong})


def test_the_same_picture_twice(program, book):
    key = {"Idempotency-Key": "one"}
    for _ in range(2):
        program.send("POST", f"items/{book.pk}/pictures", {"picture": picture()}, form=True, status=201, **key)
    assert book.pictures.count() == 1


def test_old_answers_go(program, shelf):
    program.send("POST", "places", {"name": "Study"}, status=201, **{"Idempotency-Key": "one"})
    once.forget_answers()
    assert Answered.objects.count() == 1
    Answered.objects.update(at=timezone.now() - timedelta(days=31))
    once.forget_answers()
    assert not Answered.objects.exists() and Place.objects.exists()


# ---- undoing


def test_undoing(program, sams, book):
    was = book.title
    change = program.send("PATCH", f"items/{book.pk}", {"title": "Other"})["change"]
    sams.send("POST", f"changes/{change}/undo", status=404)
    again = program.send("POST", f"changes/{change}/undo")["change"]
    assert now(book).title == was
    assert program.send("POST", f"changes/{change}/undo", status=422)["code"] == "refused"
    program.send("POST", f"changes/{again}/undo")
    assert now(book).title == "Other"
    program.send("POST", f"changes/{10**30}/undo", status=404)


def test_it_shows_among_the_changes(program, robin, book):
    program.send("PATCH", f"items/{book.pk}", {"title": "Other"})
    assert Action.objects.get().by == program.token.user
    assert "Other" in robin.get(f"/items/{book.pk}/history/").content.decode()


# ---- the description


def test_what_is_taken_is_described():
    for found in doors.DOORS.values():
        for method, one in found.items():
            assert one.takes is None or method != "GET"
            assert one.takes is None or "$ref" in one.takes or one.takes["properties"]
    assert shapes.wrong_in(shapes.MOVE, {"collection": 3}) == {}
