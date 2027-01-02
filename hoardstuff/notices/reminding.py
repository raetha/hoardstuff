"""Emails about things that should go back. One when a loan has two days left, and one when it is late, and no more
unless its day changes. Everything there is to say to one person at a time goes in one email."""

from datetime import timedelta

from django.db.models import F, Q
from django.utils import timezone

from hoardstuff import mail
from hoardstuff.inventory.models import Collection
from hoardstuff.jobs import every
from hoardstuff.lending import loans
from hoardstuff.lending.models import Loan

from . import telling
from .models import Kind

AHEAD = timedelta(days=2)
MORNING = 8  # nobody's phone should ring at midnight because a day began


def _untold(column: str):
    """The loans out whose day this column doesn't have yet."""
    found = Loan.objects.filter(Q(**{column: None}) | ~Q(**{column: F("due_on")}), returned_on=None, item__gone="")
    return found.select_related("borrower", "item__owner")


@every(minutes=60, of="loans")
def remind_of_loans() -> None:
    # Nothing is noted while there is no way to send, so whoever sets up email later still hears of it.
    if not mail.ready() or timezone.localtime().hour < MORNING:
        return
    today = timezone.localdate()
    # Not on the day it was lent: they just heard about that.
    soon = list(_untold("soon_for").filter(due_on__gte=today, due_on__lte=today + AHEAD, lent_on__lt=today))
    late = list(_untold("late_for").filter(due_on__lt=today))
    if not soon and not late:
        return
    # Without those in the bin: what is in one is still with whoever borrowed it, but its owner let go of it.
    shelves = Collection.objects.with_people().in_bulk({loan.item.collection_id for loan in soon + late})
    borrowed, given = {}, {}
    for loan in sorted(soon + late, key=lambda loan: (loan.due_on, loan.pk)):
        if loan.item.collection_id in shelves:
            loan.item.collection = shelves[loan.item.collection_id]
        if loan.borrower:
            borrowed.setdefault(loan.borrower, []).append(loan)
        if loan.late and loan.item.collection_id in shelves and not loan.item.binned_at:
            for person in loans.who_answers(loan.item):
                if person != loan.borrower:
                    given.setdefault(person, []).append(loan)
    # First, so that a mail server that is down doesn't make this start over every hour.
    for column, told in (("soon_for", soon), ("late_for", late)):
        for loan in told:
            Loan.objects.filter(pk=loan.pk).update(**{column: loan.due_on})
    link = mail.link("loans")
    for kind, template, found in ((Kind.BACK, "back", borrowed), (Kind.LATE, "late", given)):
        for person in telling.wanting(kind, found):
            telling.write(person, template, loans=found[person], link=link)
