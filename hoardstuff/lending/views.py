"""Lending things, asking for them, and the page that shows who has what."""

from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST

from hoardstuff import extras
from hoardstuff.actions import Refused
from hoardstuff.asked import page_of, refused
from hoardstuff.inventory import copies, history, private
from hoardstuff.inventory.access import shelves_of

from . import actions
from . import loans as lending
from .forms import AnswerForm, LoanForm
from .models import BorrowRequest

EARLIER = 10  # past loans to show on a thing's page
SORTS = {
    "title": (gettext_lazy("What"), lambda loan: loan.item.sort_title),
    "who": (gettext_lazy("Who has it"), lambda loan: loan.who.casefold()),
    "since": (gettext_lazy("Since"), lambda loan: loan.lent_on),
    "due": (gettext_lazy("Back by"), lambda loan: (loan.due_on is None, loan.due_on or loan.lent_on)),
}


def _back(request, loan):
    """To the page the button was on."""
    return redirect("item", loan.item_id) if "from_item" in request.POST else redirect("loans")


def loans(request):
    """What is lent out and who has it, what this person has from others, and what waits for an answer."""
    shelves = shelves_of(request.user)
    given = lending.lent_by(request.user, shelves)
    sort = request.GET.get("sort", "due")
    sort = sort if sort in SORTS else "due"
    given.sort(key=lambda loan: (SORTS[sort][1](loan), loan.item.sort_title, loan.pk))
    asked = lending.waiting_for(request.user, shelves)
    lending.tell(request.user, *(one.item for one in asked))
    copies.tell_whose(request.user, *(loan.item for loan in given), *(one.item for one in asked))
    context = {
        "lent": given, "sort": sort, "sorts": [(key, label) for key, (label, _) in SORTS.items()],
        "people": len({loan.who for loan in given}), "late": sum(bool(loan.late) for loan in given),
        "borrowed": lending.borrowed_by(request.user, shelves), "asked": asked,
        "mine": lending.asked_by(request.user, shelves), "today": timezone.localdate(),
    }  # fmt: skip
    return render(request, "loans.html", context)


def past(request):
    """What came back."""
    found = lending.lent_by(request.user, shelves_of(request.user), back=True)
    found.sort(key=lambda loan: (loan.returned_on, loan.pk), reverse=True)
    page = page_of(request, found)
    copies.tell_whose(request.user, *(loan.item for loan in page))
    return render(request, "loans_past.html", {"page": page})


def _names(user) -> list[str]:
    """The people without an account who had something before, to pick from."""
    shelves = shelves_of(user)
    known = {loan.name for back in (False, True) for loan in lending.lent_by(user, shelves, back=back)}
    return sorted(known - {""}, key=str.casefold)


def item_lend(request, pk):
    def fill(loan, along) -> LoanForm:
        return LoanForm(request.POST or None, instance=loan, item=loan.item, along=along)

    try:
        if request.method == "POST":
            did = actions.lend(request.user, pk, fill)
            history.tell(request, did.says, did.done)
            return redirect("item", pk)
        form = fill(*actions.to_lend(request.user, pk))
    except Refused as no:
        if no.form is None:
            messages.error(request, no.says)
            return redirect("item", pk)
        form = no.form
    context = {"form": form, "item": form.instance.item, "loan": None, "names": _names(request.user)}
    return render(request, "loan_form.html", context)


def loan_edit(request, pk):
    def fill(loan) -> LoanForm:
        return LoanForm(request.POST or None, instance=loan, item=loan.item)

    try:
        if request.method == "POST":
            did = actions.change(request.user, pk, fill)
            history.tell(request, did.says, did.done)
            return redirect("item", did.thing.item_id)
        form = fill(actions.open_loan(request.user, pk))
    except Refused as no:
        form = no.form
    context = {"form": form, "item": form.instance.item, "loan": form.instance, "names": _names(request.user)}
    return render(request, "loan_form.html", context)


@require_POST
def loan_back(request, pk):
    did = actions.back(request.user, pk)
    history.tell(request, did.says, did.done)
    return _back(request, did.thing)


@require_POST
def loan_delete(request, pk):
    did = actions.delete(request.user, pk)
    history.tell(request, did.says, did.done)
    return redirect("loans_past") if did.thing.returned_on else redirect("loans")


# ---- asking


@require_POST
def item_ask(request, pk):
    """Asks to borrow a thing. Or takes that back, or puts the answer away."""
    if "drop" in request.POST:
        actions.drop(request.user, pk)
        return redirect("item", pk) if "from_item" in request.POST else redirect("loans")
    messages.success(request, actions.ask(request.user, pk, request.POST.get("message", "")).says)
    return redirect("item", pk)


@require_POST
def request_answer(request, pk):
    try:
        did = actions.answer(request.user, pk, lambda: AnswerForm(request.POST), yes="yes" in request.POST)
    except Refused as no:
        if no.form:
            refused(request, no.form)
        else:
            messages.error(request, no.says)
    else:
        history.tell(request, did.says, did.done)
    return redirect("loans")


# ---- for other pages


def of_item(user, item) -> dict:
    """What a thing's page shows about lending it. Call it before anything is withheld from the thing."""
    lending.tell(user, item)
    if not extras.is_on("loans"):
        return {}
    knows = private.knows(item, user)
    found = {"can_lend": knows and (item.lent is None or item.lent.free > 0), "keeps_loans": knows}
    if knows:
        found["earlier_loans"] = list(
            item.loans.exclude(returned_on=None).select_related("borrower").order_by("-returned_on", "-pk")[:EARLIER]
        )
    if lending.can_ask(item, user):
        found |= {"can_ask": True, "asked": BorrowRequest.objects.filter(item=item, user=user).first()}
        found["has_it"] = any(loan.borrower_id == user.pk for loan in item.lent.loans) if item.lent else False
    elif item.collection.not_for_lending and not knows:
        # Someone may have asked before it was marked, or have the thing.
        found["asked"] = BorrowRequest.objects.filter(item=item, user=user).first()
        found["has_it"] = any(loan.borrower_id == user.pk for loan in item.lent.loans) if item.lent else False
    return found


def news(user, shelves) -> list[str]:
    """What someone should know on their first page: who asks for something, what the answer was, and what is late."""
    if not extras.is_on("loans"):
        return []
    shelves = {shelf.pk: shelf for shelf in shelves}
    said = [
        _("%(user)s would like to borrow %(called)s.") % {"user": one.user, "called": one.item.called}
        for one in lending.waiting_for(user, shelves)
    ]
    for one in lending.asked_by(user, shelves):
        if one.answer:
            said.append(
                (
                    _("%(person)s said yes to lending you %(called)s.")
                    if one.answer == BorrowRequest.Answer.YES
                    else _("%(person)s said no to lending you %(called)s.")
                )
                % {"person": one.answered_by or _("Its owner"), "called": one.item.called}
            )
    said += [
        _("%(called)s should be back from %(who)s.") % {"called": late.item.called, "who": late.who}
        for late in lending.lent_by(user, shelves)
        if late.late
    ]
    said += [
        _("%(called)s should go back to its owner.") % {"called": late.item.called}
        for late in lending.borrowed_by(user, shelves)
        if late.late
    ]
    return said
