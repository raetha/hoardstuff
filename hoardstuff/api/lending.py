"""The addresses for lending and borrowing. Who may know of a loan is said in lending/loans.py."""

from functools import partial

from django.utils import timezone

from hoardstuff.accounts.models import User
from hoardstuff.inventory import access
from hoardstuff.lending import actions, loans
from hoardstuff.lending.forms import AnswerForm, LoanForm
from hoardstuff.lending.models import Loan

from . import shapes, telling
from .doors import door
from .filling import all_there, done, typed, unchanged
from .reading import PAGES, paged

loan_door = partial(door, group="Loans", of="loans")


@loan_door("GET", "loans", gives=shapes.LOANS, about="Who has what now, and what waits for an answer.")
def loans_now(request):
    user, shelves = request.user, access.shelves_of(request.user)
    return {
        "lent": [telling.loan(one, kept=True) for one in _in_order(loans.lent_by(user, shelves))],
        "borrowed": [telling.loan(one, kept=False, seen=one.seen) for one in loans.borrowed_by(user, shelves)],
        "asked_of_you": [telling.borrow_request(one) for one in loans.waiting_for(user, shelves)],
        "asked_by_you": [telling.borrow_request(one) for one in loans.asked_by(user, shelves)],
    }


def _in_order(lent: list[Loan]) -> list[Loan]:
    """What is due first comes first."""
    return sorted(lent, key=lambda loan: (loan.due_on is None, loan.due_on or loan.lent_on, loan.pk))


@loan_door("GET", "loans/past", gives=shapes.page_of(shapes.LOAN), about="What you lent out and is back.",
           more="What came back last is first.", asks=PAGES)  # fmt: skip
def loans_past(request):
    found = loans.lent_by(request.user, access.shelves_of(request.user), back=True)
    found.sort(key=lambda loan: (loan.returned_on, loan.pk), reverse=True)
    return paged(request, found, lambda some: [telling.loan(one, kept=True) for one in some])


@loan_door("GET", "loans/people", gives=shapes.thing(people=shapes.many(shapes.PERSON)),
           about="Who on this server can borrow something.")  # fmt: skip
def loan_people(request):
    return {"people": [telling.person(one) for one in User.objects.filter(is_active=True).order_by("name", "pk")]}


def _form(loan: Loan, sent: dict, along=()) -> LoanForm:
    """A program sends some of it, and the rest is as it was. Who borrows it is one of two."""
    now = {
        "borrower": loan.borrower_id, "name": loan.name, "copies": loan.copies, "lent_on": telling.plain(loan.lent_on),
        "due_on": telling.plain(loan.due_on), "returned_on": telling.plain(loan.returned_on), "note": loan.note,
    }  # fmt: skip
    sent, was = {name: value for name, value in sent.items() if name != "was"}, sent.get("was", {})
    unchanged(sent, was, now)
    if sent.get("borrower") and "name" not in sent:
        now["name"] = ""
    elif sent.get("name") and "borrower" not in sent:
        now["borrower"] = None
    data = typed({name: value for name, value in (now | sent).items() if name != "along"})
    data.setlist("along", [str(one) for one in sent.get("along", ())])
    form = LoanForm(data, instance=loan, item=loan.item, along=along)
    all_there(form, [name for name in sent if sent[name] not in (None, [])])
    return form


def _told(did) -> dict:
    return {"loan": telling.loan(did.thing, kept=True), "says": did.says}


@loan_door("POST", "items/<int:pk>/lend", takes=shapes.NEW_LOAN, gives=shapes.LOAN_DONE, makes=True,
           about="Note that someone borrows a thing.",
           more="If they had asked for it, that is a yes. Someone with an account gets an email, if they want "
           "those.")  # fmt: skip
def loan_add(request, pk, sent):
    sent = {"lent_on": telling.plain(timezone.localdate())} | sent
    return _told(done(lambda: actions.lend(request.user, pk, lambda loan, along: _form(loan, sent, along))))


@loan_door("PATCH", "loans/<int:pk>", takes=shapes.LOAN_CHANGES, gives=shapes.LOAN_DONE, about="Change a loan.")
def loan_change(request, pk, sent):
    return _told(done(lambda: actions.change(request.user, pk, lambda loan: _form(loan, sent))))


@loan_door("POST", "loans/<int:pk>/back", gives=shapes.LOAN_DONE, about="Say that a thing is back.")
def loan_back(request, pk):
    return _told(actions.back(request.user, pk))


@loan_door("DELETE", "loans/<int:pk>", gives=shapes.SAYS, about="Delete a loan that never was.",
           more="This can't be undone. For a thing that came back, use `/loans/{pk}/back`.")  # fmt: skip
def loan_remove(request, pk):
    return {"says": actions.delete(request.user, pk).says}


# ---- asking


@loan_door("POST", "items/<int:pk>/ask", takes=shapes.thing(sometimes=("message",), message=shapes.TEXT),
           gives=shapes.SAYS, about="Ask to borrow a thing, or ask again after a no.",
           more="The answer is in `asked_by_you` of `/loans`.")  # fmt: skip
def borrow_ask(request, pk, sent):
    return {"says": actions.ask(request.user, pk, sent.get("message", "")).says}


@loan_door("DELETE", "items/<int:pk>/ask", gives=shapes.thing(), about="Take back that you asked for a thing, or put "
           "the answer away.")  # fmt: skip
def borrow_drop(request, pk):
    actions.drop(request.user, pk)
    return {}


@loan_door("POST", "loans/requests/<int:pk>/answer", takes=shapes.ANSWER, gives=shapes.SAYS,
           about="Say yes or no to someone who asks for a thing.")  # fmt: skip
def borrow_answer(request, pk, sent):
    def fill() -> AnswerForm:
        return AnswerForm(typed({"due_on": sent.get("due_on"), "reply": sent.get("message")}))

    return {"says": done(lambda: actions.answer(request.user, pk, fill, yes=sent["lend"])).says}
