"""Loans as a feature that can be turned off: see hoardstuff/extras."""

from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from hoardstuff.extras import Extra

from .loans import THERE
from .models import BorrowRequest, Loan


def _kept(person) -> list[str]:
    """How many, never what or whose: who has a thing isn't for every administrator to know."""
    out = Loan.objects.filter(returned_on=None, **THERE).count()
    asked = BorrowRequest.objects.filter(answer="", **THERE).count()
    back = Loan.objects.exclude(returned_on=None).count()
    return [
        text % {"total": total}
        for total, text in (
            (out, ngettext("%(total)s loan is open.", "%(total)s loans are open.", out)),
            (
                asked,
                ngettext(
                    "%(total)s request to borrow waits for an answer.",
                    "%(total)s requests to borrow wait for an answer.",
                    asked,
                ),
            ),
            (back, ngettext("%(total)s earlier loan.", "%(total)s earlier loans.", back)),
        )
        if total
    ]


EXTRA = Extra(
    key="loans",
    name=_("Loans"),
    about=_("Note who has your things and until when, and let others ask to borrow them."),
    when_off=_(
        "When it is off, loans and requests to borrow don't show anywhere, and nobody gets a reminder to bring "
        "something back. Nothing is deleted. Once it is on again, they show as before, and reminders go out for what "
        "is late by then."
    ),
    is_off=_("Loans are turned off"),
    menu=_("Loans"),
    page="loans",
    pages=frozenset({"loans", "loans_past", "loan"}),
    kept=_kept,
)
