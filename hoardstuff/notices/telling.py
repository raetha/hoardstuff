"""Emails about what others do: asking, lending, inviting. All of it is in the app too.

Only confirmed addresses get any, and only of the kinds that someone didn't turn off. Call these after the change is
saved, and not inside a transaction: the sending happens in another thread."""

from hoardstuff import mail
from hoardstuff.accounts import guesses

from .models import Kind, Muted

# What one person can cause in a quarter of an hour. With open sign-up, that can be a stranger.
TO_ONE = 5
TO_ALL = 100


def wanting(kind: Kind, people) -> list:
    """Those of these people who get this kind of email."""
    people = [one for one in people if one.is_active and one.email]
    if not people or not mail.ready():
        return []
    muted = set(Muted.objects.filter(kind=kind, user__in=people).values_list("user_id", flat=True))
    return [one for one in people if one.pk not in muted]


def write(to, template: str, **about) -> None:
    choices = f"{mail.link('account')}#emails"
    mail.later(mail.send, to.email, template, person=to, choices=choices, **about)


def _tell(kind: Kind, people, by, template: str, **about) -> None:
    for one in wanting(kind, [one for one in people if one != by]):
        if guesses.count(f"notice:{by.pk}:{one.pk}") <= TO_ONE and guesses.count(f"notice:{by.pk}") <= TO_ALL:
            write(one, template, by=str(by), **about)


def asked(item, by, message: str) -> None:
    """Someone would like to borrow a thing."""
    from hoardstuff.lending import loans

    _tell(Kind.ASKED, loans.who_answers(item), by, "asked", item=item, message=message, link=mail.link("loans"))


def refused(asked) -> None:
    _tell(Kind.LENT, [asked.user], asked.answered_by, "refused", item=asked.item, reply=asked.reply)


def lent(loan, by, *, reply: str = "", asked: bool = False) -> None:
    """Someone with an account has a thing now, because they *asked* or because someone noted it."""
    if loan.borrower:
        _tell(
            Kind.LENT, [loan.borrower], by, "lent",
            item=loan.item, since=loan.lent_on, due=loan.due_on, reply=reply, asked=asked, link=mail.link("loans"),
        )  # fmt: skip


def brought_in(group, person, by) -> None:
    """Someone is asked to join a family, or is in a group of friends now."""
    link = mail.link("groups") if group.is_family else mail.link("group", group.pk)
    _tell(Kind.GROUPS, [person], by, "family" if group.is_family else "friends", group=str(group), link=link)


def wanted(entry, by) -> None:
    """Someone scanned a thing of a type that only an administrator can add."""
    from hoardstuff.accounts.models import User

    running = User.objects.filter(is_staff=True, is_active=True)
    _tell(Kind.WANTED, running, by, "wanted", type=entry.name, link=mail.link("package", entry.key))
