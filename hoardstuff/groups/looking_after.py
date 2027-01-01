"""People in a family who don't sign in, such as small children.

They have a row in User like everyone, so that things can be theirs, but no password, no email address, and
is_active is off: whatever asks that before it signs someone in, invites them or writes to them leaves them out by
itself. Those who manage their family look after them: they decide for them, and can let them sign in later. Each is
in the one family that added them, which can't be deleted or left without them being seen to. "People who don't sign
in" in docs/architecture.md has the reasons."""

import secrets

from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _

from hoardstuff import kept
from hoardstuff.accounts.models import User
from hoardstuff.together import Clash, held

from .models import Group, GroupMember

MOST = 20  # in one family, since with an open sign-up anyone can make one


class TooMany(ValueError):
    """A family looks after as many as it can."""


@kept.until_changed(most=200)
def _keepers(person: int) -> frozenset[int]:
    """The numbers of those who look after this person."""
    families = GroupMember.objects.filter(user=person, group__kind=Group.Kind.FAMILY).values("group_id")
    found = GroupMember.objects.filter(group__in=families, manager=True).order_by()
    return frozenset(found.values_list("user_id", flat=True))


def looks_after(user, person) -> bool:
    return person.looked_after and user.pk in _keepers(person.pk)


def acts_for(user, whose) -> bool:
    """Whether what only this thing's owner may decide is up to this person."""
    return whose == user or looks_after(user, whose)


@kept.until_changed(most=200)
def kept_by(user: int) -> tuple[int, ...]:
    """The numbers of those whom someone looks after."""
    families = GroupMember.objects.filter(user=user, manager=True, group__kind=Group.Kind.FAMILY).values("group_id")
    found = GroupMember.objects.filter(group__in=families, user__looked_after=True).order_by()
    return tuple(found.values_list("user_id", flat=True))


def family_of(person) -> Group | None:
    """The family that someone who is looked after is in, or was when they started to sign in."""
    return Group.objects.filter(people__user=person, kind=Group.Kind.FAMILY).first()


@transaction.atomic
def add(group: Group, name: str) -> User:
    """Someone new in a family, by nothing but a name."""
    held(Group.objects.filter(pk=group.pk)).get()
    if group.people.filter(user__looked_after=True).count() >= MOST:
        raise TooMany
    # Nobody sees this name. They choose a real one when they start to sign in.
    person = User(name=name, username=f"looked-after-{secrets.token_hex(8)}", looked_after=True, is_active=False)
    person.set_unusable_password()
    person.save()
    group.people.create(user=person)
    return person


def opened(user, pk: int) -> User:
    """Someone who doesn't sign in, or who can now but never did, for those who look after them and for whoever runs
    the server. Anyone else is told they don't exist."""
    person = get_object_or_404(User, pk=pk)
    waiting = person.looked_after or person.is_active and person.invited
    if not waiting or not (user.is_staff or user.pk in _keepers(person.pk)):
        raise Http404
    return person


@transaction.atomic
def let_in(form) -> User:
    """Makes it an account like any other, which a link then opens. The form has their username and address."""
    now = held(User.objects.filter(pk=form.instance.pk)).first()
    if now is None or not now.looked_after:
        raise Clash
    form.instance.looked_after, form.instance.is_active = False, True
    return form.save()


def alone_with(person) -> list[User]:
    """Those whom nobody would look after any more without this person."""
    found = []
    for group in Group.objects.filter(people__user=person, kind=Group.Kind.FAMILY).prefetch_related("people__user"):
        others = [member.user for member in group.people.all() if member.user_id != person.pk]
        if not any(one.is_active for one in others):
            found += [one for one in others if one.looked_after]
    return found


def says_who(people) -> str:
    return _(", ").join(str(one) for one in people)
