"""Lending things, asking for them, and the page that shows who has what."""

from contextlib import contextmanager

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext
from django.views.decorators.http import require_POST

from hoardstuff import extras
from hoardstuff.asked import page_of, refused
from hoardstuff.inventory import additions, copies, history, private
from hoardstuff.inventory.access import open_item, shelves_of
from hoardstuff.inventory.models import Action
from hoardstuff.notices import telling
from hoardstuff.together import held

from . import loans as lending
from .forms import AnswerForm, LoanForm
from .models import BorrowRequest, Loan

NO_COPY = gettext_lazy("It is lent out already.")
EARLIER = 10  # past loans to show on a thing's page
SORTS = {
    "title": (gettext_lazy("What"), lambda loan: loan.item.sort_title),
    "who": (gettext_lazy("Who has it"), lambda loan: loan.who.casefold()),
    "since": (gettext_lazy("Since"), lambda loan: loan.lent_on),
    "due": (gettext_lazy("Back by"), lambda loan: (loan.due_on is None, loan.due_on or loan.lent_on)),
}


def _open_to_lend(user, pk: int):
    """The thing, for someone who keeps track of its loans."""
    item = open_item(user, pk)
    if not private.knows(item, user):
        raise PermissionDenied
    return item


def _open_loan(user, pk: int) -> Loan:
    loan = get_object_or_404(Loan.objects.select_related("borrower"), pk=pk)
    loan.item = _open_to_lend(user, loan.item_id)
    return loan


@contextmanager
def _changing(request, *items):
    """What is done to the loans of these things, and to who asked for them, can be undone."""
    with history.doing(request.user, Action.Kind.LOAN, *items) as done:
        history.watch_rows("loans", *items)
        history.watch_rows("asked", *items)
        yield done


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


def _loan_page(request, loan: Loan):
    item, new = loan.item, not loan.pk
    along = additions.that_go_along(item, request.user) if new else []
    along = [one for one in along if private.knows(one, request.user) and lending.free_of(one)]
    form = LoanForm(request.POST or None, instance=loan, item=item, along=along)
    if form.is_valid():
        try:
            with _changing(request, item, *(form.chosen if new else ())) as done:
                if new:
                    lending.lend(form.save(commit=False), by=request.user, along=form.chosen)
                else:
                    lending.keep(form.save(commit=False))
        except lending.NotFree:
            free = lending.free_of(item, but=None if new else loan)
            form.add_error(
                None,
                ngettext("Only %(free)s of them is here.", "Only %(free)s of them are here.", free) % {"free": free}
                if free
                else NO_COPY,
            )
        else:
            if new:
                telling.lent(loan, request.user)
            history.tell(
                request,
                _("%(called)s is lent to %(who)s.") % {"called": item.called, "who": loan.who} if new else _("Saved."),
                done,
            )
            return redirect("item", item.pk)
    earlier = {loan.name for loan in lending.lent_by(request.user, shelves_of(request.user))}
    earlier |= {loan.name for loan in lending.lent_by(request.user, shelves_of(request.user), back=True)}
    names = sorted(earlier - {""}, key=str.casefold)
    context = {"form": form, "item": item, "loan": None if new else loan, "names": names}
    return render(request, "loan_form.html", context)


def item_lend(request, pk):
    item = _open_to_lend(request.user, pk)
    if not lending.free_of(item):
        messages.error(request, NO_COPY)
        return redirect("item", pk)
    return _loan_page(request, Loan(item=item))


def loan_edit(request, pk):
    return _loan_page(request, _open_loan(request.user, pk))


@require_POST
def loan_back(request, pk):
    loan = _open_loan(request.user, pk)
    with _changing(request, loan.item) as done:
        if not loan.returned_on:
            loan.returned_on = max(loan.lent_on, timezone.localdate())
            loan.save(update_fields=["returned_on"])
    where = _(" It goes in %(path)s.") % {"path": place.path} if (place := _place_of(request.user, loan.item)) else ""
    history.tell(request, _("%(called)s is back.%(where)s") % {"called": loan.item.called, "where": where}, done)
    return _back(request, loan)


def _place_of(user, item):
    from hoardstuff.inventory.places import Places

    Places(user).tell(item)
    return item.where


@require_POST
def loan_delete(request, pk):
    loan = _open_loan(request.user, pk)
    with _changing(request, loan.item) as done:
        loan.delete()
    history.tell(request, _("The loan to %(who)s is deleted.") % {"who": loan.who}, done)
    return redirect("loans_past") if loan.returned_on else redirect("loans")


# ---- asking


@require_POST
def item_ask(request, pk):
    """Asks to borrow a thing. Or takes that back, or puts the answer away."""
    if "drop" in request.POST:
        BorrowRequest.objects.filter(item=pk, user=request.user).delete()
        return redirect("item", pk) if "from_item" in request.POST else redirect("loans")
    item = open_item(request.user, pk)
    if not lending.can_ask(item, request.user):
        raise PermissionDenied
    message = request.POST.get("message", "").strip()[:300]
    lending.ask(item, request.user, message)
    telling.asked(item, request.user, message)
    messages.success(request, _("Asked. You'll see the answer on your first page and under Loans."))
    return redirect("item", pk)


@require_POST
def request_answer(request, pk):
    asked = get_object_or_404(BorrowRequest.objects.select_related("user"), pk=pk)
    asked.item = item = open_item(request.user, asked.item_id)
    if not lending.is_theirs(item, request.user):
        raise Http404
    form = AnswerForm(request.POST)
    if not form.is_valid():
        refused(request, form)
        return redirect("loans")
    reply, no = form.cleaned_data["reply"], "yes" not in request.POST
    loan = Loan(item=item, borrower=asked.user, due_on=form.cleaned_data["due_on"])
    try:
        with _changing(request, item) as done:
            # Several can answer it, and the first answer counts.
            if not held(BorrowRequest.objects.filter(pk=pk, answer="")).first():
                messages.error(request, _("Someone else answered that already."))
                return redirect("loans")
            if no:
                asked.answer, asked.answered_by, asked.reply = BorrowRequest.Answer.NO, request.user, reply
                asked.save()
            else:
                lending.lend(loan, by=request.user, reply=reply)
    except lending.NotFree:
        messages.error(request, _("%(called)s is lent out already. Say yes once it is back.") % {"called": item.called})
        return redirect("loans")
    if no:
        telling.refused(asked)
        history.tell(request, _("%(user)s will see that you said no.") % {"user": asked.user}, done)
    else:
        telling.lent(loan, request.user, reply=reply, asked=True)
        said = _("%(called)s is lent to %(user)s.") % {"called": item.called, "user": asked.user}
        history.tell(request, said, done)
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
