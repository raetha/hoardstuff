"""Lending and borrowing through the API."""

from datetime import timedelta

import pytest
from django.utils import timezone

from hoardstuff import siteconfig
from hoardstuff.inventory import additions
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lending.models import BorrowRequest, Loan

from .test_api import Program

pytestmark = pytest.mark.django_db


@pytest.fixture
def program(people):
    return Program(people["robin"], changes=True)


@pytest.fixture
def sams(people):
    return Program(people["sam"], changes=True)


@pytest.fixture
def shared(shelf, people):
    shelf.memberships.create(user=people["sam"], role="viewer")
    return shelf


def day(ahead=0) -> str:
    return (timezone.localdate() + timedelta(days=ahead)).isoformat()


def test_lending_and_getting_it_back(program, book):
    sent = {"name": "Jo", "due_on": day(7), "note": "For the train"}
    loan = program.send("POST", f"items/{book.pk}/lend", sent, status=201)["loan"]
    assert (loan["name"], loan["borrower"], loan["lent_on"], loan["due_on"]) == ("Jo", None, day(), day(7))
    thing = program.get(f"items/{book.pk}")
    assert thing["lent"]["loans"][0]["id"] == loan["id"] and not thing["can"]["lend"]
    assert program.get("loans")["lent"] == [loan] and program.get("loans/past")["total"] == 0
    assert program.send("POST", f"items/{book.pk}/lend", {"name": "Al"}, status=422)["code"] == "refused"

    loan = program.send("POST", f"loans/{loan['id']}/back")["loan"]
    assert loan["returned_on"] == day() and program.get("loans")["lent"] == []
    assert program.get("loans/past")["items"] == [loan]
    program.send("PATCH", f"loans/{loan['id']}", {"returned_on": None})
    assert program.get("loans")["lent"][0]["note"] == "For the train"
    program.send("DELETE", f"loans/{loan['id']}")
    assert not Loan.objects.exists()


def test_what_cannot_be_lent_like_that(program, book, people):
    for sent, part in (
        ({}, "borrower"),
        ({"name": "Jo", "borrower": people["sam"].pk}, "name"),
        ({"borrower": people["robin"].pk}, "borrower"),  # it is Robin's
        ({"name": "Jo", "due_on": day(-1)}, "due_on"),
        ({"name": "Jo", "copies": 2}, "copies"),  # there is one
        ({"name": "Jo", "along": [book.pk]}, "along"),
    ):
        found = program.send("POST", f"items/{book.pk}/lend", sent, status=422)
        assert list(found["fields"]) == [part]
    assert not Loan.objects.exists()


def test_what_goes_along_is_a_loan_of_its_own(program, people):
    shelf = Collection.objects.create(
        owner=people["robin"], name="Games", type=CollectionType.objects.get(slug="board-games")
    )
    game, more = (Item.objects.create(collection=shelf, title=title) for title in ("Catan", "Catan: Seafarers"))
    additions.join(more, game)
    program.send("POST", f"items/{game.pk}/lend", {"name": "Jo", "along": [more.pk]}, status=201)
    assert {loan["item"] for loan in program.get("loans")["lent"]} == {game.pk, more.pk}


def test_changing_a_loan_that_someone_changed(program, book, people):
    loan = Loan.objects.create(item=book, name="Jo")
    found = program.send("PATCH", f"loans/{loan.pk}", {"name": "Al", "was": {"name": "Jan"}}, status=409)
    assert found["now"] == {"name": "Jo"}
    program.send("PATCH", f"loans/{loan.pk}", {"due_on": day(3), "was": {"due_on": None}})
    found = program.send("PATCH", f"loans/{loan.pk}", {"borrower": people["sam"].pk})["loan"]
    assert (found["borrower"]["id"], found["name"], found["due_on"]) == (people["sam"].pk, "", day(3))


def test_only_who_keeps_track_of_it_knows_and_changes_it(sams, program, shared, book):
    loan = Loan.objects.create(item=book, name="Jo", note="Dented")
    assert sams.get("loans") == {"lent": [], "borrowed": [], "asked_of_you": [], "asked_by_you": []}
    assert sams.get(f"items/{book.pk}")["lent"] == {"copies": 1, "loans": []}
    sams.send("POST", f"items/{book.pk}/lend", {"name": "Al"}, status=403)
    sams.send("PATCH", f"loans/{loan.pk}", {"name": "Al"}, status=403)
    sams.send("POST", f"loans/{loan.pk}/back", status=403)
    sams.send("DELETE", f"loans/{loan.pk}", status=403)
    shared.memberships.all().delete()
    sams.send("POST", f"loans/{loan.pk}/back", status=404)
    assert Loan.objects.get().returned_on is None


def test_who_has_it_sees_no_note_and_no_way_in(sams, book, people):
    Loan.objects.create(item=book, borrower=people["sam"], note="Dented")
    (loan,) = sams.get("loans")["borrowed"]
    assert loan["item"] is None and loan["title"] == book.title and "note" not in loan


def test_asking_and_answering(sams, program, shared, book):
    assert sams.get(f"items/{book.pk}")["can"]["ask"] and not program.get(f"items/{book.pk}")["can"]["ask"]
    sams.send("POST", f"items/{book.pk}/ask", {"message": "For a week?"})
    (asked,) = program.get("loans")["asked_of_you"]
    assert (asked["message"], asked["answer"]) == ("For a week?", None)
    sams.send("POST", f"loans/requests/{asked['id']}/answer", {"lend": True}, status=404)
    found = program.send("POST", f"loans/requests/{asked['id']}/answer", {"lend": True, "due_on": day(-1)}, status=422)
    assert list(found["fields"]) == ["due_on"]
    program.send("POST", f"loans/requests/{asked['id']}/answer", {"lend": False, "message": "I'm reading it"})
    (answer,) = sams.get("loans")["asked_by_you"]
    assert (answer["answer"], answer["reply"]) == ("no", "I'm reading it")
    program.send("POST", f"loans/requests/{asked['id']}/answer", {"lend": True}, status=422)  # it was answered

    sams.send("POST", f"items/{book.pk}/ask", {})
    program.send("POST", f"loans/requests/{asked['id']}/answer", {"lend": True, "due_on": day(7)})
    assert sams.get("loans")["borrowed"][0]["due_on"] == day(7)
    sams.send("DELETE", f"items/{book.pk}/ask")
    assert not BorrowRequest.objects.exists()
    program.send("POST", f"items/{book.pk}/ask", {}, status=403)


def test_a_server_without_loans(program, book):
    siteconfig.save("loans", "")
    for method, address in (("GET", "loans"), ("POST", f"items/{book.pk}/lend")):
        found = program.get(address, status=404) if method == "GET" else program.send(method, address, {}, status=404)
        assert found["code"] == "turned_off"
    can = program.get(f"items/{book.pk}")["can"]
    assert not can["lend"] and not can["ask"]


def test_an_email_goes_out_once_it_is_saved(program, people, book, outbox):
    people["sam"].email = "sam@example.org"
    people["sam"].save()
    headers = {"Idempotency-Key": "one"}
    for _again in range(2):
        program.send("POST", f"items/{book.pk}/lend", {"borrower": people["sam"].pk}, status=201, **headers)
    assert Loan.objects.count() == 1 and len(outbox) == 1


def test_what_is_done_to_loans_can_be_undone(program, book):
    lent = program.send("POST", f"items/{book.pk}/lend", {"name": "Kim"}, status=201)
    at = f"loans/{lent['loan']['id']}"
    done = program.send("DELETE", at)
    assert not Loan.objects.exists()
    program.send("POST", f"changes/{done['change']}/undo")
    loan = Loan.objects.get()
    done = program.send("POST", f"loans/{loan.pk}/back")
    program.send("POST", f"changes/{done['change']}/undo")
    loan.refresh_from_db()
    assert loan.returned_on is None
