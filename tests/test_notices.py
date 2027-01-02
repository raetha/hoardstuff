"""Emails about loans, requests to borrow, families and groups, and who gets which."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from hoardstuff import siteconfig
from hoardstuff.accounts import addresses
from hoardstuff.groups.models import Group
from hoardstuff.inventory.models import Collection, CollectionType, Item
from hoardstuff.lending.models import BorrowRequest, Loan
from hoardstuff.notices import reminding, telling
from hoardstuff.notices.models import Kind


def day(ago=0):
    return timezone.localdate() - timedelta(days=ago)


@pytest.fixture(autouse=True)
def at_ten(monkeypatch):
    """The same day it is, at ten in the morning."""
    now = timezone.localtime().replace(hour=10)
    monkeypatch.setattr(timezone, "now", lambda: now)


@pytest.fixture
def everyone(people, outbox):
    """All three have confirmed their addresses."""
    for name, person in people.items():
        addresses.confirm(person, f"{name}@example.org")
    return people


@pytest.fixture
def shared(shelf, people):
    shelf.memberships.create(user=people["sam"], role="viewer")
    return shelf


def went_to(outbox) -> list[str]:
    return sorted(message.to[0].partition("@")[0] for message in outbox)


def ask(client, person, item, message="For the holidays"):
    client.force_login(person)
    return client.post(reverse("item_ask", args=[item.pk]), {"message": message})


def answer(client, person, **values):
    client.force_login(person)
    return client.post(reverse("request_answer", args=[BorrowRequest.objects.get().pk]), values)


# ---- asking and answering


def test_a_request_goes_to_the_owner_and_the_answer_back(client, everyone, shared, book, outbox):
    ask(client, everyone["sam"], book)
    assert went_to(outbox) == ["robin"]
    assert outbox[0].subject == "Sam would like to borrow The Hobbit"
    assert "“For the holidays”" in outbox[0].body and "https://hoard.example.org/loans/" in outbox[0].body
    assert "https://hoard.example.org/account/#emails" in outbox[0].body

    answer(client, everyone["robin"], yes="1", due_on=day(-9), reply="Mind the cover")
    assert went_to(outbox[1:]) == ["sam"] and outbox[1].subject == "You can borrow The Hobbit"
    due = day(-9)
    assert f"back by {due.day} {due:%B %Y}." in outbox[1].body and "“Mind the cover”" in outbox[1].body


def test_a_no_is_told_too(client, everyone, shared, book, outbox):
    ask(client, everyone["sam"], book, message="")
    assert "“" not in outbox[0].body
    answer(client, everyone["robin"], no="1", reply="")
    assert outbox[1].to == ["sam@example.org"] and "Robin said no" in outbox[1].body


def test_what_is_everyones_asks_whoever_can_say_yes(client, everyone, family, outbox):
    films = Collection.objects.create(
        owner=everyone["alex"], name="Films", type=CollectionType.objects.get(slug="dvds"), joint=True
    )
    films.memberships.create(group=family, role="member")
    films.memberships.create(user=everyone["robin"], role="viewer")
    ask(client, everyone["robin"], Item.objects.create(collection=films, title="Jaws"))
    assert went_to(outbox) == ["alex", "sam"]


def test_noting_a_loan_tells_who_has_it(client, everyone, book, outbox):
    client.force_login(everyone["robin"])
    client.post(
        reverse("item_lend", args=[book.pk]),
        {"lent_on": day(), "name": "", "borrower": everyone["sam"].pk, "note": "Never gives things back"},
    )
    assert went_to(outbox) == ["sam"] and outbox[0].subject == "The Hobbit is lent to you"
    assert "gives things back" not in outbox[0].body  # the note is the lender's own
    client.post(reverse("loan", args=[Loan.objects.get().pk]), {"lent_on": day(), "borrower": everyone["sam"].pk})
    assert len(outbox) == 1


# ---- families and groups


def test_people_hear_of_an_invitation_and_of_a_group(client, everyone, outbox):
    client.force_login(everyone["alex"])
    client.post(reverse("groups"), {"name": "Home", "kind": "family", "people": [everyone["sam"].pk]})
    client.post(reverse("groups"), {"name": "Chess club", "kind": "friends", "people": [everyone["sam"].pk]})
    assert [message.subject for message in outbox] == [
        "Alex asks you to join “Home”",
        "You're in “Chess club” now",
    ]
    club = Group.objects.get(name="Chess club")
    assert f"https://hoard.example.org/groups/{club.pk}/" in outbox[1].body
    client.post(reverse("group_person", args=[club.pk]), {"user": everyone["robin"].pk})
    assert outbox[2].to == ["robin@example.org"]


def test_nobody_can_flood_someone(client, everyone, shared, book, outbox):
    for _ in range(telling.TO_ONE + 4):
        ask(client, everyone["sam"], book)
        client.post(reverse("item_ask", args=[book.pk]), {"drop": "1"})
    assert len(outbox) == telling.TO_ONE


# ---- what someone wants


def test_people_choose_what_they_get(client, everyone, shared, book, outbox):
    client.force_login(everyone["robin"])
    page = client.get(reverse("account")).text
    kinds = len(Kind) - 1  # the one about types is for administrators
    assert page.count('name="emails"') == kinds and page.count("checked> <span>") == kinds
    kept = [kind for kind in Kind.values if kind != Kind.ASKED]
    client.post(reverse("account_emails"), {"emails": kept})
    assert list(everyone["robin"].muted.values_list("kind", flat=True)) == ["asked"]
    ask(client, everyone["sam"], book)
    assert not outbox and BorrowRequest.objects.exists()

    client.force_login(everyone["robin"])
    client.post(reverse("account_emails"), {"emails": Kind.values})
    ask(client, everyone["sam"], book)
    assert len(outbox) == 1


def test_only_confirmed_addresses_get_any(client, people, shared, book, outbox):
    type(people["robin"]).objects.filter(pk=people["robin"].pk).update(email=None, new_email="typed@example.org")
    ask(client, people["sam"], book)
    assert not outbox


def test_without_a_mail_server_there_is_nothing_to_choose(client, people, shared, book):
    assert ask(client, people["sam"], book).status_code == 302
    assert 'id="emails"' not in client.get(reverse("account")).text


# ---- reminders


def test_a_loan_is_mentioned_before_and_after_its_day(client, everyone, book, outbox):
    loan = Loan.objects.create(item=book, borrower=everyone["sam"], lent_on=day(9), due_on=day(-3))
    reminding.remind_of_loans()
    assert not outbox
    Loan.objects.update(due_on=day(-2))
    for _ in range(2):
        reminding.remind_of_loans()
    assert went_to(outbox) == ["sam"] and outbox[0].subject == "Time to give back The Hobbit"

    Loan.objects.update(due_on=day(1))
    for _ in range(2):
        reminding.remind_of_loans()
    assert went_to(outbox[1:]) == ["robin", "sam"]
    late = {message.to[0]: message for message in outbox[1:]}
    assert late["robin@example.org"].subject == "The Hobbit should be back from Sam"
    assert "should have been back by" in late["sam@example.org"].body

    # More time, then late once more.
    client.force_login(everyone["robin"])
    client.post(reverse("loan", args=[loan.pk]), {"borrower": everyone["sam"].pk, "lent_on": day(9), "due_on": day(-1)})
    reminding.remind_of_loans()
    assert went_to(outbox[3:]) == ["sam"]
    client.post(reverse("loan_back", args=[loan.pk]))
    Loan.objects.update(due_on=day(2))
    reminding.remind_of_loans()
    assert len(outbox) == 4


def test_one_email_says_it_all(everyone, shelf, book, outbox):
    dune = Item.objects.create(collection=shelf, title="Dune")
    for item, who in ((book, "Jo"), (dune, "Priya")):
        Loan.objects.create(item=item, name=who, lent_on=day(30), due_on=day(3))
    reminding.remind_of_loans()
    assert [message.subject for message in outbox] == ["2 things you lent out are late"]
    assert "- The Hobbit: Jo should have" in outbox[0].body and "- Dune: Priya should have" in outbox[0].body


def test_the_owner_hears_nothing_of_what_is_in_the_bin(everyone, book, outbox):
    Loan.objects.create(item=book, borrower=everyone["sam"], lent_on=day(9), due_on=day(1))
    Item.everything.update(binned_at=timezone.now())
    reminding.remind_of_loans()
    assert went_to(outbox) == ["sam"]


def test_reminders_wait_for_the_morning_and_for_a_mail_server(everyone, book, outbox, monkeypatch):
    Loan.objects.create(item=book, name="Jo", lent_on=day(9), due_on=day(1))
    siteconfig.save("mail_host", "")
    reminding.remind_of_loans()
    siteconfig.save("mail_host", "smtp.example.org")
    ten = timezone.localtime()
    monkeypatch.setattr(timezone, "now", lambda: ten.replace(hour=3))
    reminding.remind_of_loans()
    assert not outbox
    monkeypatch.setattr(timezone, "now", lambda: ten)
    reminding.remind_of_loans()
    assert went_to(outbox) == ["robin"]
