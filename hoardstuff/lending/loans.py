"""Who has what, and who may know.

- Whoever may see what a thing cost (private.knows) keeps track of its loans: its owner, the collection's managers,
  and for everyone's things whoever adds to the collection. They see who has it, and since when.
- The person who has it sees that too, also when they can't open its collection. They hold it, after all.
- Everyone else who sees the thing only learns that it is lent out. A public page says nothing.
- A request to borrow goes to whoever the thing belongs to, and only they answer it. For someone who doesn't sign in,
  that is who looks after them.
- Lending a box set lends what is in it. The other way round the box is still at home, just not complete."""

from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from hoardstuff import extras
from hoardstuff.groups.looking_after import acts_for
from hoardstuff.inventory import private
from hoardstuff.inventory.models import ADDS, HERE, Item
from hoardstuff.together import Clash, held

from .models import BorrowRequest, Loan

# Not what is in the bin, sold, given away or lost. Its loans are kept, and show again when it is put back.
THERE = {f"item__{name}": value for name, value in HERE.items()}


class NotFree(ValueError):
    """Every copy is lent out already."""


def is_theirs(item, user) -> bool:
    """Whether it is this person who says if a thing may be borrowed."""
    whose, role = item.belongs_to, item.collection.role_of(user)
    return role in ADDS if whose is None else role is not None and acts_for(user, whose)


def who_answers(item) -> list:
    """Everyone for whom is_theirs is true and who can answer. The thing has to have its collection."""
    shelf = item.collection
    return [one for one in [shelf.owner, *shelf.roles] if not one.looked_after and is_theirs(item, one)]


def can_ask(item, user) -> bool:
    """Whether they can ask to borrow it: they see it, its collection isn't marked as not for lending, and someone else
    is there to say yes or no."""
    shelf, whose = item.collection, item.belongs_to
    if shelf.not_for_lending or shelf.role_of(user) is None or is_theirs(item, user):
        return False
    if whose and whose.looked_after:
        return bool(who_answers(item))
    return whose is None or (whose.is_active and shelf.role_of(whose) is not None)


# ---- what is out


@dataclass
class Out:
    """That a thing is lent out, as far as one person may know."""

    copies: int  # of the thing
    out: int = 0
    loans: list = field(default_factory=list)  # only the ones they may know about

    @property
    def free(self) -> int:
        return max(0, self.copies - self.out)

    @property
    def late(self) -> bool:
        return any(loan.late for loan in self.loans)

    @property
    def says(self) -> str:
        if self.copies > 1:
            return _("%(out)s of %(copies)s lent out") % {"out": min(self.out, self.copies), "copies": self.copies}
        return _("Lent to %(who)s") % {"who": self.loans[0].who} if self.loans else _("Lent out")


def out(user, items) -> dict[int, Out]:
    """The things among these that are lent out, by number. Each has to have its collection already. For things that
    this person can open, never for a public page. Nothing is while loans are turned off."""
    if not extras.is_on("loans"):
        return {}
    known = {}  # what each loan is about: the thing itself, and what is in it
    for item in items:
        for pk in {item.pk, item.box_id} - {None}:
            known.setdefault(pk, []).append(item)
    # Few things are out at a time, so all of them are read rather than asking for thousands by number.
    asked = Loan.objects.filter(returned_on=None)
    asked = asked.filter(item__in=list(known)) if len(known) <= 200 else asked
    found = {}
    for loan in asked.select_related("borrower").order_by("lent_on", "pk"):
        for item in known.get(loan.item_id, ()):
            lent = found.setdefault(item.pk, Out(item.copies))
            lent.out += loan.copies
            if loan.borrower_id == user.pk or private.knows(item, user):
                lent.loans.append(loan)
    return found


def tell(user, *items) -> None:
    """Gives each thing `lent`: what this person may know about it being out, or None when it isn't."""
    found = out(user, items) if items else {}
    for item in items:
        item.lent = found.get(item.pk)


def _with_things(loans):
    return loans.select_related(
        "borrower", "item__owner", "item__collection__type", "item__collection__owner"
    )  # fmt: skip


def _opened(rows, shelves: dict) -> list:
    """The rows whose thing is in one of these collections, each with that collection."""
    found = []
    for row in rows:
        if row.item.collection_id in shelves:
            row.item.collection = shelves[row.item.collection_id]
            found.append(row)
    return found


def lent_by(user, shelves: dict, *, back: bool = False) -> list[Loan]:
    """The loans this person keeps track of: what is out now, or what came *back*."""
    loans = Loan.objects.filter(returned_on__isnull=not back, item__collection__in=list(shelves), **THERE)
    return [loan for loan in _opened(_with_things(loans), shelves) if private.knows(loan.item, user)]


def borrowed_by(user, shelves: dict) -> list[Loan]:
    """What this person has from others now, also when its owner put it in the bin: they still hold it. `seen` says
    whether they can open its page."""
    found = list(_with_things(Loan.objects.filter(borrower=user, returned_on=None, item__gone="")))
    for loan in found:
        loan.seen = loan.item.collection_id in shelves and not loan.item.binned_at
        if loan.seen:
            loan.item.collection = shelves[loan.item.collection_id]
    return sorted(found, key=lambda loan: (loan.due_on is None, loan.due_on or loan.lent_on, loan.pk))


def waiting_for(user, shelves: dict) -> list[BorrowRequest]:
    """What others ask this person for."""
    asked = BorrowRequest.objects.filter(answer="", item__collection__in=list(shelves), **THERE).exclude(user=user)
    asked = _opened(asked.select_related("user", "item__owner"), shelves)
    # Someone who can't see the thing any more isn't asking for it either.
    return [one for one in asked if is_theirs(one.item, user) and one.item.collection.role_of(one.user)]


def asked_by(user, shelves: dict) -> list[BorrowRequest]:
    """What this person asked for, with the answers they haven't put away yet."""
    asked = BorrowRequest.objects.filter(user=user, item__collection__in=list(shelves), **THERE)
    return _opened(asked.select_related("answered_by", "item__owner"), shelves)


# ---- lending and taking back


def free_of(item, *, but: Loan | None = None) -> int:
    """How many copies are at home, not counting one loan that is being changed."""
    lent = Loan.objects.filter(Q(item=item) | Q(item__contents=item), returned_on=None)
    lent = lent.exclude(pk=but.pk if but else None)
    return max(0, item.copies - (lent.aggregate(n=Sum("copies"))["n"] or 0))


@transaction.atomic
def keep(loan: Loan) -> None:
    """Saves a loan. Raises NotFree when more would be out than there are."""
    # Locked, so that two people can't lend the same copy to two others.
    item = held(Item.objects.filter(pk=loan.item_id)).first()
    if item is None:
        raise Clash
    if not loan.returned_on and loan.copies > free_of(item, but=loan):
        raise NotFree
    loan.save()


@transaction.atomic
def lend(loan: Loan, *, by, reply: str = "", along=()) -> None:
    """Notes that someone has a thing now. If they had asked for it, that is a yes. What goes *along* gets a loan of
    its own, since it can come back by itself."""
    keep(loan)
    for one in along:
        keep(Loan(item=one, borrower=loan.borrower, name=loan.name, lent_on=loan.lent_on, due_on=loan.due_on))
    if loan.borrower:
        asked = BorrowRequest.objects.filter(item=loan.item_id, user=loan.borrower, answer="")
        asked.update(answer=BorrowRequest.Answer.YES, answered_by=by, reply=reply)


def ask(item, user, message: str) -> None:
    """Asks for it, or asks again after a no."""
    again = {"message": message, "asked_at": timezone.now(), "answer": "", "answered_by": None, "reply": ""}
    BorrowRequest.objects.update_or_create(item=item, user=user, defaults=again)


def keep_name_of(person) -> None:
    """Before an account is deleted: whoever lent them something still has to know who has it."""
    Loan.objects.filter(borrower=person, returned_on=None).update(borrower=None, name=str(person)[: Loan.LONGEST_NAME])
