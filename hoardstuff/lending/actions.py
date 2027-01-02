"""What people do with what they lend and borrow. Who may is said in loans.py."""

from contextlib import contextmanager

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext

from hoardstuff.actions import Did, Refused, checked
from hoardstuff.inventory import additions, history, private
from hoardstuff.inventory.access import open_item
from hoardstuff.inventory.models import Action
from hoardstuff.inventory.places import Places
from hoardstuff.notices import telling
from hoardstuff.together import held

from . import loans
from .models import BorrowRequest, Loan

NO_COPY = gettext_lazy("It is lent out already.")


@contextmanager
def _changing(person, *items):
    """What is done to the loans of these things, and to who asked for them, can be undone."""
    with history.doing(person, Action.Kind.LOAN, *items) as done:
        history.watch_rows("loans", *items)
        history.watch_rows("asked", *items)
        yield done


def open_to_lend(person, pk: int):
    """The thing, for someone who keeps track of its loans."""
    item = open_item(person, pk)
    if not private.knows(item, person):
        raise PermissionDenied
    return item


def open_loan(person, pk: int) -> Loan:
    loan = get_object_or_404(Loan.objects.select_related("borrower"), pk=pk)
    loan.item = open_to_lend(person, loan.item_id)
    return loan


def to_lend(person, pk: int) -> tuple[Loan, list]:
    """A new loan of a thing, and what could go along with it, such as a game's expansions."""
    item = open_to_lend(person, pk)
    if not loans.free_of(item):
        raise Refused(NO_COPY)
    along = additions.that_go_along(item, person)
    return Loan(item=item), [one for one in along if private.knows(one, person) and loans.free_of(one)]


def _too_many(form, item, but: Loan | None = None) -> Refused:
    free = loans.free_of(item, but=but)
    says = ngettext("Only %(free)s of them is here.", "Only %(free)s of them are here.", free) % {"free": free}
    form.add_error(None, says if free else NO_COPY)
    return Refused(form=form)


def lend(person, pk: int, fill) -> Did:
    """*fill* makes a LoanForm for a new loan, with what could go along."""
    form = checked(fill(*to_lend(person, pk)))
    loan = form.save(commit=False)
    try:
        with _changing(person, loan.item, *form.chosen) as done:
            loans.lend(loan, by=person, along=form.chosen)
    except loans.NotFree:
        raise _too_many(form, loan.item) from None
    telling.lent(loan, person)
    return Did(done, _("%(called)s is lent to %(who)s.") % {"called": loan.item.called, "who": loan.who}, loan)


def change(person, pk: int, fill) -> Did:
    """*fill* makes a LoanForm for the loan as it is now."""
    with _changing(person, open_loan(person, pk).item) as done:
        form = checked(fill(open_loan(person, pk)))
        loan = form.save(commit=False)
        try:
            loans.keep(loan)
        except loans.NotFree:
            raise _too_many(form, loan.item, loan) from None
    return Did(done, _("Saved."), loan)


def back(person, pk: int) -> Did:
    """It is home again. Says where it goes."""
    loan = open_loan(person, pk)
    with _changing(person, loan.item) as done:
        if not loan.returned_on:
            loan.returned_on = max(loan.lent_on, timezone.localdate())
            loan.save(update_fields=["returned_on"])
    Places(person).tell(loan.item)
    where = _(" It goes in %(path)s.") % {"path": loan.item.where.path} if loan.item.where else ""
    return Did(done, _("%(called)s is back.%(where)s") % {"called": loan.item.called, "where": where}, loan)


def delete(person, pk: int) -> Did:
    """For a loan that never was."""
    loan = open_loan(person, pk)
    with _changing(person, loan.item) as done:
        loan.delete()
    return Did(done, _("The loan to %(who)s is deleted.") % {"who": loan.who}, loan)


# ---- asking


def ask(person, pk: int, message: str) -> Did:
    """Asks to borrow a thing, or asks again after a no."""
    item = open_item(person, pk)
    if not loans.can_ask(item, person):
        raise PermissionDenied
    message = message.strip()[:300]
    loans.ask(item, person, message)
    telling.asked(item, person, message)
    return Did(None, _("Asked. You'll see the answer on your first page and under Loans."), item)


def drop(person, pk: int) -> None:
    """Takes back that they asked for a thing, or puts the answer away. Also for one that they can't see any more."""
    BorrowRequest.objects.filter(item=pk, user=person).delete()


def answer(person, pk: int, fill, *, yes: bool) -> Did:
    """Says yes or no to someone who asks. *fill* makes an AnswerForm."""
    asked = get_object_or_404(BorrowRequest.objects.select_related("user"), pk=pk)
    asked.item = item = open_item(person, asked.item_id)
    if not loans.is_theirs(item, person):
        raise Http404
    said = checked(fill()).cleaned_data
    about = {"called": item.called, "user": asked.user}
    loan = Loan(item=item, borrower=asked.user, due_on=said["due_on"])
    try:
        with _changing(person, item) as done:
            # Several can answer it, and the first answer counts.
            if not held(BorrowRequest.objects.filter(pk=pk, answer="")).first():
                raise Refused(_("Someone else answered that already."))
            if yes:
                loans.lend(loan, by=person, reply=said["reply"])
            else:
                asked.answer, asked.answered_by, asked.reply = BorrowRequest.Answer.NO, person, said["reply"]
                asked.save()
    except loans.NotFree:
        raise Refused(_("%(called)s is lent out already. Say yes once it is back.") % about) from None
    if yes:
        telling.lent(loan, person, reply=said["reply"], asked=True)
        return Did(done, _("%(called)s is lent to %(user)s.") % about, loan)
    telling.refused(asked)
    return Did(done, _("%(user)s will see that you said no.") % about)
