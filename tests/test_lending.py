"""Lending: who has what, who may know, and asking for it."""

import json
from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lending import loans
from hoardstuff.lending.models import BorrowRequest, Loan

LOANS = "/loans/"


def day(ago=0):
    return timezone.localdate() - timedelta(days=ago)


@pytest.fixture
def shared(shelf, people):
    """Robin's books, which Sam can look at."""
    shelf.memberships.create(user=people["sam"], role="viewer")
    return shelf


@pytest.fixture
def films(people, family):
    """The family's, where things are everyone's."""
    found = Collection.objects.create(
        owner=people["alex"], name="Films", type=CollectionType.objects.get(slug="dvds"), joint=True
    )
    found.memberships.create(group=family, role="member")
    return found


def page(client, item):
    return client.get(reverse("item", args=[item.pk])).text


def lend(client, item, **values):
    return client.post(reverse("item_lend", args=[item.pk]), {"lent_on": day(), "name": "", **values})


def test_lending_to_someone_without_an_account_and_getting_it_back(client, people, book):
    client.force_login(people["robin"])
    lend(client, book, name="  Jo   from work ", lent_on=day(9), due_on=day(2), note="For the train")
    loan = Loan.objects.get()
    assert (loan.who, loan.late) == ("Jo from work", 2)
    for text in (client.get(LOANS).text, page(client, book)):
        assert "Jo from work" in text and "2 days late" in text
    assert "The Hobbit should be back from Jo from work." in client.get("/").text

    client.post(reverse("loan_back", args=[loan.pk]))
    loan.refresh_from_db()
    assert loan.returned_on == day()
    assert "Nothing of yours is lent out" in client.get(LOANS).text
    assert "Jo from work" in client.get(reverse("loans_past")).text
    assert "should be back" not in client.get("/").text

    # Said by mistake: it is still out.
    client.post(reverse("loan", args=[loan.pk]), {"name": "Jo", "lent_on": day(9), "returned_on": ""})
    loan.refresh_from_db()
    assert loan.returned_on is None and loan.name == "Jo"
    client.post(reverse("loan_delete", args=[loan.pk]))
    assert not Loan.objects.exists()


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"name": "Jo", "lent_on": day(-1)},
        {"name": "Jo", "due_on": day(1)},
        {"name": "Jo", "borrower": "sam"},
        {"borrower": "robin"},  # it is Robin's
    ],
)
def test_a_loan_that_makes_no_sense_is_refused(client, people, book, values):
    client.force_login(people["robin"])
    if "borrower" in values:
        values = values | {"borrower": people[values["borrower"]].pk}
    assert lend(client, book, **values).status_code == 200
    assert not Loan.objects.exists()


def test_there_are_only_so_many_copies(client, people, book):
    Item.objects.filter(pk=book.pk).update(copies=3)
    client.force_login(people["robin"])
    lend(client, book, name="Jo", copies=2)
    assert "2 of 3 lent out" in client.get(reverse("collection", args=[book.collection_id]), {"view": "covers"}).text
    assert "Only 1 of them is here." in lend(client, book, name="Kim", copies=2).text
    assert lend(client, book, name="Kim", copies=1).status_code == 302
    assert "lent out already" in client.get(reverse("item_lend", args=[book.pk]), follow=True).text
    assert loans.free_of(book) == 0


def test_who_has_it_is_for_whoever_looks_after_it_and_the_borrower(client, people, shared, book):
    shared.public_token = "t" * 32
    shared.save()
    Loan.objects.create(item=book, name="Jo from work", note="Secret", due_on=day(3))
    client.force_login(people["sam"])
    look = [
        page(client, book), client.get("/").text, client.get(LOANS).text,
        client.get(reverse("search"), {"q": "hobbit"}).text,
        *(client.get(reverse("collection", args=[shared.pk]), {"view": v}).text for v in ("shelf", "covers", "list")),
    ]  # fmt: skip
    # A whole name: two letters turn up by chance in the random tokens of a page's forms.
    assert not any("Jo from work" in text or "Secret" in text or "days late" in text for text in look)
    assert "Lent out" in look[3] and "Lent out" in look[5] and "It is lent out now" in look[0]
    assert "Should be back" not in look[3]
    for name in ("loan", "loan_back", "loan_delete"):
        url = reverse(name, args=[Loan.objects.get().pk])
        assert client.post(url).status_code == 403

    client.logout()
    for name, args in (("public", []), ("public_item", [book.pk])):
        text = client.get(reverse(name, args=[shared.public_token, *args])).text
        assert "Hobbit" in text and "ent out" not in text and "Jo from work" not in text


def test_a_borrower_sees_what_they_have_even_from_a_closed_collection(client, people, book):
    client.force_login(people["robin"])
    lend(client, book, borrower=people["alex"].pk, note="Has a stain")
    client.force_login(people["alex"])
    text = client.get(LOANS).text
    assert "The Hobbit" in text and "from Robin" in text
    assert "stain" not in text and reverse("item", args=[book.pk]) not in text
    assert client.get(reverse("item", args=[book.pk])).status_code == 404


def test_asking_and_a_yes(client, people, shared, book):
    client.force_login(people["sam"])
    client.post(reverse("item_ask", args=[book.pk]), {"message": "For the holidays?"})
    assert "There is no answer yet" in page(client, book)
    asked = BorrowRequest.objects.get()
    answer = reverse("request_answer", args=[asked.pk])
    assert client.post(answer, {"yes": 1}).status_code == 404  # not Sam's to say

    client.force_login(people["robin"])
    assert "Sam would like to borrow The Hobbit." in client.get("/").text
    assert "For the holidays?" in client.get(LOANS).text
    client.post(answer, {"yes": 1, "due_on": day(-14), "reply": "Enjoy"})
    loan = Loan.objects.get()
    assert (loan.borrower, loan.due_on, loan.lent_on) == (people["sam"], day(-14), day())
    assert "would like" not in client.get("/").text

    client.force_login(people["sam"])
    assert "Robin said yes to lending you The Hobbit." in client.get("/").text
    text = client.get(LOANS).text
    assert "Enjoy" in text and "You have from others" in text
    assert "You have borrowed it" in page(client, book)
    client.post(reverse("item_ask", args=[book.pk]), {"drop": 1})
    assert "said yes" not in client.get("/").text


def test_a_no_and_asking_again(client, people, shared, book):
    loans.ask(book, people["sam"], "")
    client.force_login(people["robin"])
    client.post(reverse("request_answer", args=[BorrowRequest.objects.get().pk]), {"no": 1, "reply": "It's fragile"})
    assert not Loan.objects.exists()
    client.force_login(people["sam"])
    assert "fragile" in page(client, book).replace("&#x27;", "'")
    client.post(reverse("item_ask", args=[book.pk]))
    asked = BorrowRequest.objects.get()
    assert (asked.answer, asked.reply) == ("", "")


def test_a_yes_has_to_wait_while_it_is_out(client, people, shared, book):
    Loan.objects.create(item=book, name="Jo")
    loans.ask(book, people["sam"], "")
    client.force_login(people["robin"])
    text = client.get(LOANS).text
    assert "Say yes once it is back" in text and "Yes, lend it" not in text
    client.post(reverse("request_answer", args=[BorrowRequest.objects.get().pk]), {"yes": 1})
    assert Loan.objects.count() == 1 and BorrowRequest.objects.get().answer == ""


def test_lending_it_to_who_asked_answers_them(client, people, shared, book):
    loans.ask(book, people["sam"], "")
    client.force_login(people["robin"])
    lend(client, book, borrower=people["sam"].pk)
    assert BorrowRequest.objects.get().answer == "yes"


def test_a_request_goes_to_the_things_owner_not_to_a_manager(client, people, shared, book):
    shared.memberships.create(user=people["alex"], role="manager")
    loans.ask(book, people["sam"], "")
    client.force_login(people["alex"])
    assert "would like to borrow" not in client.get(LOANS).text
    asked = BorrowRequest.objects.get()
    assert client.post(reverse("request_answer", args=[asked.pk]), {"no": 1}).status_code == 404


def test_a_request_is_gone_when_its_asker_cannot_see_the_thing_any_more(client, people, shared, book):
    loans.ask(book, people["sam"], "")
    shared.memberships.all().delete()
    client.force_login(people["robin"])
    assert "would like to borrow" not in client.get("/").text
    client.force_login(people["sam"])
    assert "Hobbit" not in client.get(LOANS).text
    assert client.post(reverse("item_ask", args=[book.pk])).status_code == 404


def test_everyones_things_are_lent_by_whoever_shares_them(client, people, films):
    alien = Item.objects.create(collection=films, title="Alien", added_by=people["alex"])
    films.memberships.create(user=people["robin"], role="viewer")
    client.force_login(people["sam"])
    assert client.post(reverse("item_ask", args=[alien.pk])).status_code == 403  # it is Sam's too
    loans.ask(alien, people["robin"], "")
    assert "Robin would like to borrow Alien." in client.get("/").text
    lend(client, alien, borrower=people["robin"].pk)
    client.force_login(people["alex"])
    assert "Robin" in client.get(LOANS).text


def test_its_place_is_where_it_goes_back_to(client, people, book):
    from hoardstuff.inventory import places

    book.place = places.from_text("Study > Shelf 2", people["robin"])
    book.save()
    client.force_login(people["robin"])
    assert "Where it is" in page(client, book)
    lend(client, book, name="Jo")
    assert "Goes back to" in page(client, book)
    text = client.post(reverse("loan_back", args=[Loan.objects.get().pk]), follow=True).text
    assert "It goes in Study › Shelf 2." in text


def test_search_finds_what_is_out(client, people, shelf, book):
    Item.objects.create(collection=shelf, title="Dune")
    Loan.objects.create(item=book, name="Jo", due_on=day(1), lent_on=day(5))
    client.force_login(people["robin"])
    for key in ("out", "late"):
        text = client.get(reverse("search"), {"lent": key}).text
        assert "<strong>The Hobbit" in text and "<strong>Dune" not in text


def test_an_export_has_the_loans_for_whoever_may_know(client, people, shared, book):
    Loan.objects.create(item=book, name="Jo", lent_on=day(5))
    Loan.objects.create(item=book, name="Kim", lent_on=day(50), returned_on=day(40))

    def export(person, kind):
        client.force_login(people[person])
        return client.get(reverse("export_file"), {"collection": shared.pk, "format": kind}).content.decode("utf-8-sig")

    [thing] = json.loads(export("robin", "json"))["collections"][0]["items"]
    assert [(loan["to"], "returned_on" in loan) for loan in thing["loans"]] == [("Jo", False), ("Kim", True)]
    table = export("robin", "csv")
    assert "Lent to" in table and "Jo" in table and "Kim" not in table
    assert "loans" not in json.loads(export("sam", "json"))["collections"][0]["items"][0]
    assert "Lent to" not in export("sam", "csv")


def test_who_has_it_stays_known_when_the_borrower_deletes_their_account(client, people, shared, book):
    from hoardstuff.accounts.models import User

    Loan.objects.create(item=book, borrower=people["sam"])
    Loan.objects.create(item=book, borrower=people["sam"], lent_on=day(9), returned_on=day(8))
    loans.ask(book, people["sam"], "")
    client.force_login(people["sam"])
    client.post(reverse("account_delete"), {"confirm": "sam"})
    assert not User.objects.filter(username="sam").exists()
    assert [(loan.borrower, loan.who, loan.returned_on) for loan in Loan.objects.all()] == [(None, "Sam", None)]
    assert not BorrowRequest.objects.exists()


def test_the_page_takes_as_many_queries_for_20_loans_as_for_one(client, people, shelf, book):
    client.force_login(people["robin"])

    def queries():
        with CaptureQueriesContext(connection) as seen:
            client.get(LOANS)
            client.get("/")
            client.get(reverse("collection", args=[shelf.pk]), {"view": "covers"})
        return len(seen)

    Loan.objects.create(item=book, borrower=people["sam"])
    queries()
    one = queries()
    for n in range(20):
        item = Item.objects.create(collection=shelf, title=f"Book {n}")
        Loan.objects.create(item=item, borrower=people["sam"])
    assert queries() == one
