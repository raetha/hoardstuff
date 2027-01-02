"""Programs that give things files, codes and what goes with them, and that change several at once."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from hoardstuff.inventory import places
from hoardstuff.inventory.models import Collection, CollectionType, Item

from .test_api import Program

pytestmark = pytest.mark.django_db
PDF = b"%PDF-1.7\nA receipt\n%%EOF"


@pytest.fixture
def program(people):
    return Program(people["robin"], changes=True)


@pytest.fixture
def sams(people):
    return Program(people["sam"], changes=True)


def receipt(name="receipt.pdf", content=PDF):
    return SimpleUploadedFile(name, content)


# ---- files


def test_files(program, sams, book, shelf, people):
    sent = {"file": receipt(), "what": "receipt"}
    found = program.send("POST", f"items/{book.pk}/files", sent, form=True, status=201)
    (one,) = found["item"]["files"]
    assert (one["id"], one["title"], one["what"], one["kind"], one["size"], one["shared"]) == (
        found["file"], "receipt.pdf", "receipt", "pdf", len(PDF), False,
    )  # fmt: skip
    answer = program.browser.get(one["address"], headers=program.headers)
    assert b"".join(answer.streaming_content) == PDF and answer["Content-Type"] == "application/pdf"
    assert program.browser.get(one["address"]).status_code == 401

    shelf.memberships.create(user=people["sam"], role="viewer")
    assert sams.get(f"items/{book.pk}")["files"] == []  # what it cost is for its owner
    sams.get(one["address"], status=404)
    sams.send("PATCH", f"items/{book.pk}/files/{one['id']}", {"shared": True}, status=403)
    was = found["item"]["version"]
    found = program.send("PATCH", f"items/{book.pk}/files/{one['id']}", {"shared": True})
    assert found["item"]["files"][0]["shared"] and found["item"]["version"] != was
    assert len(sams.get(f"items/{book.pk}")["files"]) == 1
    assert sams.browser.get(one["address"], headers=sams.headers).status_code == 200

    gone = program.send("DELETE", f"items/{book.pk}/files/{one['id']}")
    assert gone["item"]["files"] == []
    program.get(one["address"], status=404)
    program.send("POST", f"changes/{gone['change']}/undo")
    assert len(program.get(f"items/{book.pk}")["files"]) == 1


def test_what_is_no_file(program, book):
    address = f"items/{book.pk}/files"
    assert "file" in program.send("POST", address, {"what": "rules"}, form=True, status=422)["fields"]
    assert "file" in program.send("POST", address, {"file": "a text"}, form=True, status=422)["fields"]
    sent = {"file": receipt(), "what": "a bill"}
    assert "what" in program.send("POST", address, sent, form=True, status=422)["fields"]
    sent = {"file": receipt("page.html", b"<script>")}
    assert program.send("POST", address, sent, form=True, status=422)["code"] == "refused"
    assert not book.attachments.exists()


# ---- codes


def test_codes(program, sams, book, shelf, people):
    other = Item.objects.create(collection=shelf, title="Dune")
    found = program.send("POST", f"items/{book.pk}/tags", {"code": "0042"}, status=201)
    assert found["code"] == "0042" and found["item"]["tags"] == ["0042"]
    assert program.get("tags?code=0042") == {"code": "0042", "items": [book.pk], "places": []}
    assert sams.get("tags?code=0042")["items"] == []

    taken = program.send("POST", f"items/{other.pk}/tags", {"code": "0042"}, status=422)
    assert taken["code"] == "taken" and "The Hobbit" in taken["detail"]
    program.send("POST", f"items/{other.pk}/tags", {"code": "0042", "instead": True}, status=201)
    assert program.get("tags?code=0042")["items"] == [other.pk]
    gone = program.send("DELETE", f"items/{other.pk}/tags?code=0042")
    assert gone["item"]["tags"] == []
    program.send("DELETE", f"items/{other.pk}/tags?code=0042", status=404)
    program.send("POST", f"changes/{gone['change']}/undo")
    assert program.get(f"items/{other.pk}")["tags"] == ["0042"]

    made = program.send("POST", f"items/{book.pk}/tags", {}, status=201)
    label = f"https://elsewhere.example/at/{made['code']}"
    assert program.get(f"tags?code={label}")["items"] == [book.pk]
    sams.send("POST", f"items/{book.pk}/tags", {"code": "1"}, status=404)


def test_a_code_for_one_of_several_copies(program, book):
    Item.objects.filter(pk=book.pk).update(copies=3)
    found = program.send("POST", f"items/{book.pk}/tags", {"code": "7", "one": True}, status=201)
    assert found["item"]["id"] != book.pk and found["item"]["copies"] == 1
    assert program.get(f"items/{book.pk}")["copies"] == 2


def test_codes_of_places(program, sams, people):
    box = places.from_text("Attic > Box 3", people["robin"])
    found = program.send("POST", f"places/{box.pk}/tags", {"code": "A-3"}, status=201)
    assert found["place"]["tags"] == ["A-3"]
    assert program.get("tags?code=a-3")["places"] == [box.pk]
    assert program.get(f"tags?code={box.code}")["places"] == [box.pk]
    sams.send("POST", f"places/{box.pk}/tags", {"code": "B"}, status=404)
    assert program.send("DELETE", f"places/{box.pk}/tags?code=A-3")["place"]["tags"] == []


# ---- what goes with it


def test_what_goes_with_it(program, people, book):
    games = Collection.objects.create(
        owner=people["robin"], name="Games", type=CollectionType.objects.get(slug="board-games")
    )
    base, more = (Item.objects.create(collection=games, title=title) for title in ("Catan", "Seafarers"))
    found = program.send("POST", f"items/{more.pk}/goes-with", {"items": [base.pk]})
    assert found["item"]["goes_with"] == [base.pk]
    assert program.send("DELETE", f"items/{more.pk}/goes-with/{base.pk}")["item"]["goes_with"] == []
    program.send("POST", f"items/{more.pk}/goes-with", {"items": [10**6]}, status=422)
    program.send("POST", f"items/{book.pk}/goes-with", {"items": [base.pk]}, status=404)


# ---- several at once


@pytest.fixture
def three(shelf, people):
    return [
        Item.objects.create(
            collection=shelf,
            title=title,
            notes="Old",
            owner=people["robin"],
            condition="good",
            data={"subjects": ["Space"], "format": "Hardcover"},
        )  # fmt: skip
        for title in ("Dune", "Foundation", "Hyperion")
    ]


def test_changing_several(program, three, people):
    place = places.from_text("Study", people["robin"])
    numbers = [one.pk for one in three]
    sent = {
        "items": numbers, "set": {"condition": "", "place": place.pk, "signed": True, "details": {"format": "Ebook"}},
        "add": {"notes": "From the fair", "details": {"subjects": ["Doe, a deer"]}}, "status": "read",
    }  # fmt: skip
    found = program.send("POST", "items/change", sent)
    assert found["changed"] == 3
    for one in (program.get(f"items/{pk}") for pk in numbers):
        assert one["condition"] == "" and one["place"]["id"] == place.pk and one["signed"]
        assert one["details"] == {"subjects": ["Space", "Doe, a deer"], "format": "Ebook"}
        assert one["notes"] == "Old\nFrom the fair" and one["yours"]["status"] == "read"
    sent = {"items": numbers, "take_out": {"details": {"subjects": ["space"]}}, "set": {"notes": "", "place": None}}
    sent["set"]["signed"] = False
    program.send("POST", "items/change", sent)
    one = program.get(f"items/{numbers[0]}")
    assert one["details"]["subjects"] == ["Doe, a deer"] and one["notes"] == "" and one["place"] is None
    assert not one["signed"]
    program.send("POST", f"changes/{found['change']}/undo")


def test_emptying_what_nothing_has(program, three):
    found = program.send("POST", "items/change", {"items": [three[0].pk], "set": {"store": ""}})
    assert found["changed"] == 0 and found["change"] is None and found["says"]


def test_what_several_cant_have(program, three):
    numbers = [one.pk for one in three]
    for sent, name in (
        ({"set": {"details": {"nothing": "x"}}}, "details.nothing"),
        ({"set": {"details": {"pages": "many"}}}, "details.pages"),
        ({"set": {"copies": None}}, "set.copies"),
        ({"set": {"signed": None}}, "set.signed"),
        ({"set": {"place": 10**6}}, "place"),
        ({"set": {"owner": 10**6}}, "owner"),
        ({"set": {"title": "Same"}}, "set.title"),
        ({"add": {"details": {"format": "Ebook"}}}, "details.format"),
        ({"set": {"notes": "x"}, "add": {"notes": "y"}}, "notes"),
        ({"status": "nowhere"}, "status"),
    ):
        wrong = program.send("POST", "items/change", {"items": numbers} | sent, status=422)
        assert name in wrong["fields"], (sent, wrong)
    assert program.send("POST", "items/change", {"items": numbers}, status=422)["code"] == "refused"
    assert program.send("POST", "items/change", {"items": [], "set": {"year": 1}}, status=422)["code"] == "refused"
    program.send("POST", "items/change", {"items": list(range(2001)), "set": {"year": 1}}, status=422)


def test_several_of_someone_else(sams, three, shelf, people):
    numbers = [one.pk for one in three]
    shelf.memberships.create(user=people["sam"], role="member")
    mine = Item.objects.create(collection=shelf, title="Mine", owner=people["sam"], added_by=people["sam"])
    found = sams.send("POST", "items/change", {"items": [*numbers, mine.pk], "set": {"maker": "Sam"}})
    assert found["changed"] == 1 and "3" in found["says"]
    found = sams.send("POST", "items/remove", {"items": numbers, "why": "bin"})
    assert found["changed"] == 0 and Item.objects.filter(pk__in=numbers).count() == 3


def test_moving_and_removing_several(program, three, people):
    numbers = [one.pk for one in three]
    made = program.send("POST", "collections", {"name": "Science fiction", "type": "books"}, status=201)["collection"]
    found = program.send("POST", "items/move", {"items": numbers, "collection": made["id"]})
    assert found["changed"] == 3 and program.get(f"collections/{made['id']}")["things"] == 3
    program.send("POST", "items/move", {"items": numbers, "collection": 10**6}, status=422)
    found = program.send("POST", "items/remove", {"items": numbers[:2], "why": "sold", "to": "Kim"})
    assert found["changed"] == 2 and Item.everything.get(pk=numbers[0]).gone_on
    program.send("POST", f"changes/{found['change']}/undo")
    assert program.get(f"collections/{made['id']}")["things"] == 3


# ---- collections


def test_collections(program, sams, shelf, people):
    found = program.send("POST", "collections", {"name": "Films", "type": "nothing"}, status=422)
    assert "type" in found["fields"]
    made = program.send("POST", "collections", {"name": "Ours", "type": "books"}, status=201)["collection"]
    assert made["role"] == "owner" and not Collection.objects.get(pk=made["id"]).memberships.exists()

    Collection.objects.filter(pk=shelf.pk).update(view="list", not_for_lending=True)
    sent = {"name": "My books", "was": {"name": shelf.name}}
    found = program.send("PATCH", f"collections/{shelf.pk}", sent)["collection"]
    shelf.refresh_from_db()
    assert found["name"] == shelf.name == "My books" and shelf.view == "list" and shelf.not_for_lending
    assert program.send("PATCH", f"collections/{shelf.pk}", sent)["collection"]["name"] == "My books"
    sent["name"] = "Books"
    assert program.send("PATCH", f"collections/{shelf.pk}", sent, status=409)["now"] == {"name": "My books"}
    assert "color" in program.send("PATCH", f"collections/{shelf.pk}", {"color": "mud"}, status=422)["fields"]
    found = program.send("PATCH", f"collections/{shelf.pk}", {"belongs_to_everyone": True})["collection"]
    assert found["belongs_to_everyone"]
    shelf.memberships.create(user=people["sam"], role="manager")
    sams.send("PATCH", f"collections/{shelf.pk}", {"name": "Sam's"}, status=403)


def test_asking_the_source_again(program, book, monkeypatch):
    program.send("POST", f"items/{book.pk}/refresh", status=404)
    Item.objects.filter(pk=book.pk).update(source="openlibrary", source_id="OL1M")

    def fresh(thing):
        Item.objects.filter(pk=thing.pk).update(title="The Hobbit, or There and Back Again")
        return True

    monkeypatch.setattr("hoardstuff.inventory.source_actions.ask_again", fresh)
    found = program.send("POST", f"items/{book.pk}/refresh")
    assert found["item"]["title"].endswith("Back Again") and "Updated from" in found["says"]
