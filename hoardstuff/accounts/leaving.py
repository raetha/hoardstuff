"""Deleting an account, with everything that is that person's.

What others have in the same collections stays theirs. So a collection that holds something of theirs goes on to
one of them, and in a family the person can leave their own things to someone too. "When someone leaves" in
docs/architecture.md has the rules."""

import shutil

from django import forms
from django.db import transaction
from django.db.models import Q
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from hoardstuff.connections.models import Connection
from hoardstuff.groups.models import Group
from hoardstuff.importing.models import Restoring, Upload
from hoardstuff.inventory import private
from hoardstuff.inventory.models import ADDS, HERE, Collection, CollectionType, Item, Membership, Place
from hoardstuff.inventory.parting import bring_fields
from hoardstuff.inventory.wording import counted
from hoardstuff.lending.loans import keep_name_of
from hoardstuff.together import Clash

from .models import User

DELETE = "delete"


def only_admin(person) -> bool:
    """Whether others would be left on a server that nobody runs."""
    others = User.objects.exclude(pk=person.pk)
    return others.exists() and not others.filter(is_staff=True, is_active=True).exists()


class Stake:
    """What someone has in one collection, and who could have it after them."""

    def __init__(self, shelf: Collection, person):
        self.shelf, self.runs = shelf, shelf.owner_id == person.pk
        adding = {one for one, role in shelf.roles.items() if role in ADDS}
        mine = Q(owner=person)
        if self.runs and not (shelf.joint and adding):  # else what has no owner is everyone's
            mine |= Q(owner=None)
        # Also what was let go or is in the bin: nothing of theirs stays, and nothing of someone else's goes.
        everything = shelf.items(manager="everything")
        self.things = everything.filter(mine)
        self.mine = 0 if shelf.binned_at else shelf.items.filter(mine).count()
        self.others = everything.exclude(mine)
        self.removed, self.left = self.things.count() - self.mine, self.others.count()
        self.families = [
            share.group
            for share in shelf.memberships.all()
            if share.group and share.group.is_family and person in [member.user for member in share.group.people.all()]
        ]
        family = {member.user for group in self.families for member in group.people.all() if member.user.is_active}
        if person.looked_after and shelf.owner.is_active:
            family.add(shelf.owner)  # who shared it with them by name
        self.heirs = sorted(family - {person}, key=lambda one: (str(one).lower(), one.pk)) if self.mine else []
        self.next = self._next(person, adding) if self.runs and self.left else None

    def _next(self, person, adding):
        """Who looks after the collection when its owner's own things go: whoever may do most there already."""
        having = User.objects.filter(owned_items__collection=self.shelf).exclude(pk=person.pk).distinct()
        steps = Membership.Role.values
        role = self.shelf.roles.get
        found = adding | set(having)
        for one in [one for one in found if one.looked_after]:  # they can't open it, so it goes to their family
            found |= set(User.objects.filter(group_memberships__group__people__user=one, is_active=True))
            found -= {one, person}
        return max(
            found or adding | set(having),
            key=lambda one: (one.is_active, steps.index(role(one)) if role(one) else -1, -one.pk),
        )

    @property
    def _things(self) -> str:
        return counted(self.shelf.type, self.mine)

    @property
    def all_yours(self) -> str:
        """What is this person's, also what is in the bin, sold, given away or lost, which nobody can be left."""
        about = {"things": self._things, "removed": counted(self.shelf.type, self.removed)}
        if not self.mine:
            return _("%(removed)s that you removed") % about
        if self.removed:
            return _("your %(things)s and %(removed)s that you removed") % about
        return _("your %(things)s") % about

    def field(self) -> forms.ChoiceField:
        about = {"things": self._things, "next": self.next}
        if self.runs and not self.left:
            delete, leave = _("Delete it, with my %(things)s"), _("Leave it to %(person)s")
        elif self.runs:
            delete = _("Delete my %(things)s, and leave the rest to %(next)s")
            leave = _("Leave all of it to %(person)s")
        else:
            delete, leave = _("Delete my %(things)s"), _("Leave my %(things)s to %(person)s")
        groups = _(" and ").join(str(group) for group in self.families)
        return forms.ChoiceField(
            label=_("%(name)s, shared with %(groups)s") % {"name": self.shelf.name, "groups": groups},
            choices=[
                ("", _("Choose…")), (DELETE, delete % about),
                *((str(one.pk), leave % {**about, "person": one}) for one in self.heirs),
            ],
        )  # fmt: skip


def _unmanaged(person) -> dict:
    """The groups that nobody would manage without this person, and who could. Who doesn't sign in never could:
    looking_after.alone_with() asks for something else first when only they are left."""
    found = {}
    for group in Group.objects.filter(people__user=person).prefetch_related("people__user"):
        others = [member for member in group.people.all() if member.user_id != person.pk]
        if others and not any(member.manager and member.user.is_active for member in others):
            found[group] = [member for member in others if member.user.is_active] or others
    return found


class LeaveForm(forms.Form):
    """Asks only what can't be worked out, then deletes the account."""

    confirm_label = gettext_lazy("Type your username, “%(username)s”, to confirm")
    not_it = gettext_lazy("That isn't your username.")

    def __init__(self, *args, person, **kwargs):
        super().__init__(*args, **kwargs)
        self.person = person
        shelves = Collection.everything.filter(Q(owner=person) | Q(items__owner=person)).distinct().with_people()
        self.stakes = [Stake(shelf, person) for shelf in shelves]
        self.groups = _unmanaged(person)
        self.ask()
        self.questions = [self[name] for name in self.fields]
        self.fields["confirm"] = forms.CharField(
            label=self.confirm_label % {"username": person if person.looked_after else person.username},
            widget=forms.TextInput(attrs={"autocomplete": "off", "autocapitalize": "none", "spellcheck": "false"}),
        )

    def ask(self) -> None:
        for stake in self.stakes:
            if stake.heirs:
                self.fields[f"things-{stake.shelf.pk}"] = stake.field()
        for group, members in self.groups.items():
            if len(members) > 1:
                self.fields[f"manager-{group.pk}"] = forms.ChoiceField(
                    label=_("Who manages %(group)s after you?") % {"group": group},
                    choices=[("", _("Choose…")), *((str(member.pk), str(member.user)) for member in members)],
                )

    def heir(self, stake: Stake):
        """Who gets what is theirs in this collection, or None when it is deleted."""
        chosen = self.cleaned_data.get(f"things-{stake.shelf.pk}", DELETE)
        return None if chosen == DELETE else next(one for one in stake.heirs if str(one.pk) == chosen)

    @property
    def typed(self) -> str:
        """What confirms it, in lower case."""
        return self.person.username

    # What happens without asking, for the page.

    @property
    def deleted(self) -> list[Stake]:
        return [stake for stake in self.stakes if stake.runs and not stake.heirs and not stake.left]

    @property
    def leaves_removed(self) -> bool:
        """Whether something goes that no question mentions."""
        return any(stake.heirs and stake.removed for stake in self.stakes)

    @property
    def passed_on(self) -> list[Stake]:
        return [stake for stake in self.stakes if stake.runs and not stake.heirs and stake.left]

    @property
    def taken_out(self) -> list[Stake]:
        return [stake for stake in self.stakes if not stake.runs and not stake.heirs]

    @property
    def new_managers(self) -> list[tuple]:
        return [(group, members[0].user) for group, members in self.groups.items() if len(members) == 1]

    def clean_confirm(self):
        if self.cleaned_data["confirm"].strip().lower() != self.typed:
            raise forms.ValidationError(self.not_it)
        return self.cleaned_data["confirm"]

    @transaction.atomic
    def leave(self) -> None:
        folders = [one.folder for model in (Upload, Restoring) for one in model.objects.filter(user=self.person)]
        transaction.on_commit(lambda: [shutil.rmtree(folder, ignore_errors=True) for folder in folders])
        for stake in self.stakes:
            _settle(stake, self.heir(stake))
        for group, members in self.groups.items():
            chosen = self.cleaned_data.get(f"manager-{group.pk}", str(members[0].pk))
            group.people.filter(pk=chosen).update(manager=True)
        # A group of one goes with its only member, and the family's places and keys with it.
        for group in Group.objects.filter(people__user=self.person):
            if not group.people.exclude(user=self.person).exists():
                _delete_held(family=group)
                group.delete()
        keep_name_of(self.person)
        _delete_types(self.person)
        _delete_held(user=self.person)
        # The database takes everything else along: ways in, devices, places, keys, linked accounts, and what they
        # made of things. What they added to other people's things stays, without their name.
        User.objects.get(pk=self.person.pk).delete()


class RemoveForm(LeaveForm):
    """For whoever runs the server, about someone else. Running the server opens nobody's collections, so this
    names none of them, and asks one thing about all that is shared in a family."""

    confirm_label = gettext_lazy("Type their username, “%(username)s”, to confirm")
    not_it = gettext_lazy("That isn't their username.")
    KEEP = "keep"

    @property
    def typed(self) -> str:
        return str(self.person).strip().lower() if self.person.looked_after else self.person.username

    def ask(self) -> None:
        if self.person.looked_after:  # nobody knows their username
            self.confirm_label = gettext_lazy("Type their name, “%(username)s”, to confirm")
            self.not_it = gettext_lazy("That isn't their name.")
        if any(stake.heirs for stake in self.stakes):
            self.fields["things"] = forms.ChoiceField(
                label=_("Their things in collections they share with their family"),
                choices=[
                    ("", _("Choose…")), (self.KEEP, _("Leave them to whoever manages the family")),
                    (DELETE, _("Delete them")),
                ],
            )  # fmt: skip

    def heir(self, stake: Stake):
        if not stake.heirs or self.cleaned_data["things"] == DELETE:
            return None
        managing = {member.user for group in stake.families for member in group.people.all() if member.manager}
        return next((one for one in stake.heirs if one in managing), stake.heirs[0])

    @property
    def total(self) -> int:
        return sum(stake.mine for stake in self.stakes)


def _settle(stake: Stake, heir) -> None:
    if heir:
        stake.things.filter(**HERE).update(owner=heir)
    Item.joined.filter(collection=stake.shelf).delete()  # what only waited in case it is undone
    stake.things.delete()  # all of them, or what an heir didn't get: what they had removed or sold
    if not stake.runs:
        return
    if heir or stake.left:
        _pass_on(stake.shelf, heir or stake.next)
    else:
        # Nobody can add to it from here on. What someone added since the question was asked doesn't go with it.
        list(Collection.everything.select_for_update().filter(pk=stake.shelf.pk))
        if stake.others.all().exists():
            raise Clash
        stake.shelf.delete()


def _pass_on(shelf: Collection, to) -> None:
    """Makes a collection someone else's. Its things keep the fields that its owner had added for them."""
    bring_fields(shelf.items(manager="everything"), shelf, to)
    shelf.memberships.filter(user=to).delete()
    Collection.everything.filter(pk=shelf.pk).update(owner=to)
    private.file_again(Collection.everything.filter(owner=to, type=shelf.type_id).select_related("type"))


def _delete_held(**holder) -> None:
    """Places and keys, which belong to a person or a family. On MariaDB, Django empties such a key before it deletes
    the holder, and these may not be without one, so they go first."""
    Place.objects.filter(**holder).delete()
    Connection.objects.filter(**holder).delete()


def _delete_types(person) -> None:
    """The types they made, except those that someone else uses."""
    for kind in CollectionType.objects.filter(created_by=person, builtin=False):
        others = kind.personal_to.exclude(user=person)
        used = kind.collections(manager="everything").exists()
        if not used and not any(one.fields for one in others):
            kind.delete()
