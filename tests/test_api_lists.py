"""Lists and favorites through the API."""

import pytest

from hoardstuff import siteconfig
from hoardstuff.inventory import covers
from hoardstuff.inventory.models import Item
from hoardstuff.lists.keeping import put
from hoardstuff.lists.models import ThingList

from .test_api import Program

pytestmark = pytest.mark.django_db


@pytest.fixture
def program(people):
    return Program(people["robin"], changes=True)


@pytest.fixture
def sams(people):
    return Program(people["sam"], changes=True)


@pytest.fixture
def best(people, book):
    found = ThingList.objects.create(owner=people["robin"], name="Best of 2026")
    put(found, [book.pk])
    return found


def test_a_list_from_start_to_end(program, book, shelf):
    other = Item.objects.create(collection=shelf, title="Dune")
    found = program.send("POST", "lists", {"name": "  Best  of 2026", "color": "moss"}, status=201)["list"]
    assert (found["name"], found["role"], found["things"], found["color"]) == ("Best of 2026", "owner", 0, "moss")
    at = f"lists/{found['id']}"
    done = program.send("POST", f"{at}/items", {"items": [book.pk, other.pk, book.pk]})
    assert [one["item"] for one in program.get(f"{at}/items")["items"]] == [other.pk, book.pk]
    assert program.get(f"items/{book.pk}")["yours"]["lists"] == [{"id": found["id"], "name": "Best of 2026"}]
    program.send("POST", f"changes/{done['change']}/undo")
    assert program.get(at)["things"] == 0

    program.send("PATCH", at, {"note": "Read these", "was": {"note": ""}})
    found = program.send("PATCH", at, {"note": "Or not", "was": {"note": "?"}}, status=409)
    assert found["now"] == {"note": "Read these"}
    program.send("DELETE", at)
    assert not ThingList.objects.exists() and Item.objects.count() == 2


def test_what_a_list_cannot_be(program, best):
    for sent, part in (
        ({"name": " "}, "name"),
        ({"name": "best of 2026"}, "name"),
        ({"name": "x", "color": "x"}, "color"),
    ):
        assert list(program.send("POST", "lists", sent, status=422)["fields"]) == [part]


def test_the_heart(program, book):
    program.send("PUT", f"items/{book.pk}/favorite")
    (found,) = program.get("lists")["lists"]
    assert found["favorites"] and found["things"] == 1
    assert list(program.send("PATCH", f"lists/{found['id']}", {"name": "Mine"}, status=422)["fields"]) == ["name"]
    program.send("DELETE", f"items/{book.pk}/favorite")
    assert program.get("lists")["lists"][0]["things"] == 0


def test_someone_else_sees_what_the_list_may_show(sams, best, book, people, settings, tmp_path, picture):
    settings.MEDIA_ROOT = tmp_path
    covers.choose(book, covers.add(book, covers.read(picture()), by=people["robin"]))
    book.price = 12
    book.save()
    sams.get(f"lists/{best.pk}", status=404)
    best.memberships.create(user=people["sam"])
    (found,) = sams.get("lists")["lists"]
    assert found["role"] == "look" and "shared_with" not in found
    (one,) = sams.get(f"lists/{best.pk}/items")["items"]
    assert one["only_here"] and one["title"] == book.title and not one["can_take_out"]
    answer = sams.browser.get(one["cover"]["small"], headers=sams.headers)
    assert answer.status_code == 200 and answer["Content-Type"] == "image/jpeg"
    sams.get(f"items/{book.pk}", status=404)
    sams.send("PUT", f"items/{book.pk}/favorite", status=404)
    assert not ThingList.objects.filter(owner=people["sam"]).exists()


def test_who_can_put_things_in(sams, program, best, book, shelf, people):
    share = best.memberships.create(user=people["sam"])
    shelf.memberships.create(user=people["sam"], role="viewer")
    other = Item.objects.create(collection=shelf, title="Dune")
    for method, rest, sent in (
        ("POST", "/items", {"items": [other.pk]}),
        ("PATCH", "", {"name": "x"}),
        ("DELETE", "", None),
    ):
        sams.send(method, f"lists/{best.pk}{rest}", sent, status=403)
    share.adds = True
    share.save()
    sams.send("POST", f"lists/{best.pk}/items", {"items": [other.pk]})
    sams.send("DELETE", f"lists/{best.pk}/items/{book.pk}", status=403)
    sams.send("DELETE", f"lists/{best.pk}/items/{other.pk}")
    assert program.get(f"lists/{best.pk}")["things"] == 1


def test_things_that_someone_cannot_see_stay_out(sams, people, book):
    mine = ThingList.objects.create(owner=people["sam"], name="Mine")
    found = sams.send("POST", f"lists/{mine.pk}/items", {"items": [book.pk]}, status=422)
    assert found["code"] == "refused" and not mine.entries.exists()


def test_a_server_without_lists(program, best):
    siteconfig.save("lists", "")
    assert program.get(f"lists/{best.pk}", status=404)["code"] == "turned_off"
