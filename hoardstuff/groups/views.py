from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff.asked import number
from hoardstuff.inventory.models import Collection
from hoardstuff.inventory.parting import PartingForm, left_behind, lost_without
from hoardstuff.notices import telling
from hoardstuff.together import held

from . import looking_after
from .forms import AddPersonForm, GroupForm, KeptForm, NewGroupForm
from .models import Group, Invitation


def _open(user, pk, *, manage=False, change=False) -> Group:
    """The group, for someone in it. Anyone else is told it doesn't exist. With *change*, nobody else can change who is
    in it until the transaction is over: two managers could each leave it to the other."""
    if change:
        list(held(Group.objects.filter(pk=pk)))
    group = get_object_or_404(Group, pk=pk, people__user=user)
    group.managed = group.people.filter(user=user, manager=True).exists()
    if manage and not group.managed:
        raise PermissionDenied
    return group


def _bring_in(group: Group, person, asked_by) -> str:
    """Adds a friend, or asks someone to join a family. Says what happened."""
    if group.is_family:
        group.invitations.get_or_create(user=person, defaults={"asked_by": asked_by})
        return _("%(person)s is asked to join %(group)s, on their first page.") % {"person": person, "group": group}
    group.people.get_or_create(user=person)
    return _("%(person)s is in %(group)s.") % {"person": person, "group": group}


def invitations_for(user):
    return user.invitations.select_related("group", "asked_by").order_by("pk")


@require_POST
def group_answer(request, pk):
    """What someone who was asked to join says to that."""
    with transaction.atomic():
        invitation = get_object_or_404(
            held(Invitation.objects.filter(user=request.user)), group__in=Group.objects.filter(pk=pk)
        )
        found = invitation.group
        invitation.delete()
        if joined := "yes" in request.POST:
            found.people.get_or_create(user=request.user)
    if joined:
        messages.success(request, _("You're in %(group)s.") % {"group": found})
        return redirect("group", pk)
    messages.success(request, _("You didn't join %(group)s.") % {"group": found})
    return redirect("groups")


def groups(request):
    """The groups someone is in, and a form to make another."""
    form = NewGroupForm(request.POST or None, user=request.user)
    if form.is_valid():
        with transaction.atomic():
            group = form.save()
            group.people.create(user=request.user, manager=True)
            for person in form.cleaned_data["people"]:
                _bring_in(group, person, request.user)
        for person in form.cleaned_data["people"]:
            telling.brought_in(group, person, request.user)
        messages.success(
            request,
            _("%(group)s is ready. Share a collection with it from that collection's settings.") % {"group": group},
        )
        return redirect("group", group.pk)
    mine = Group.objects.filter(people__user=request.user).prefetch_related("people__user")
    context = {"form": form, "groups": mine, "invitations": invitations_for(request.user)}
    context["left_behind"] = left_behind(request.user)
    return render(request, "groups.html", context)


def group(request, pk):
    found = _open(request.user, pk)
    form = GroupForm(request.POST or None, instance=found, user=request.user)
    if request.method == "POST":
        if not found.managed:
            raise PermissionDenied
        if form.is_valid():
            form.save()
            messages.success(request, _("Saved."))
            return redirect("group", pk)
        found.refresh_from_db()
    context = {"group": found, "form": form, "add": AddPersonForm(group=found), "add_kept": KeptForm(prefix="kept")}
    context["people"] = found.people.select_related("user")
    context["asked"] = found.invitations.select_related("user") if found.managed else []
    return render(request, "group.html", context)


def _is_needed(request, found, member) -> bool:
    """Whether nobody would manage the group without this person. Says so."""
    needed = member.manager and not found.people.filter(manager=True).exclude(pk=member.pk).exists()
    if needed:
        messages.error(
            request,
            _("%(group)s needs someone who manages it. Pick another manager first, or delete it.") % {"group": found},
        )
    return needed


def group_leave(request, pk):
    """Asks someone who leaves where their own things go, out of the collections they won't see any more."""
    found = _open(request.user, pk)
    member = found.people.get(user=request.user)
    if _is_needed(request, found, member):
        return redirect("group", pk)
    answers = request.POST if request.method == "POST" else None
    lost = lost_without(found, request.user)
    form = PartingForm(answers, person=request.user, shelves=lost)
    if form.is_valid():
        with transaction.atomic():
            found = _open(request.user, pk, change=True)
            member = found.people.get(user=request.user)
            if _is_needed(request, found, member):
                return redirect("group", pk)
            member.delete()
            told = form.take()
        left = _("You left %(group)s.") % {"group": found}
        messages.success(request, f"{left} {told}".strip())
        return redirect("groups")
    shared = Collection.objects.filter(owner=request.user, memberships__group=found)
    return render(request, "group_leave.html", {"group": found, "form": form, "lost": lost, "shared": shared})


@require_POST
def group_person(request, pk):
    """Adds or asks someone, lets them manage, or takes them out. Someone who takes themselves out is asked about
    their things first."""
    found = _open(request.user, pk)
    member = None
    if "member" in request.POST:
        member = get_object_or_404(found.people, pk=number(request.POST["member"]))
    if member and member.user_id == request.user.pk and "remove" in request.POST:
        return redirect("group_leave", pk)
    if not found.managed:
        raise PermissionDenied
    if (asked := request.POST.get("asked", "")).isdecimal():
        found.invitations.filter(pk=number(asked)).delete()
        messages.success(request, _("Taken back."))
        return redirect("group", pk)
    if member is None:
        form = AddPersonForm(request.POST, group=found)
        if form.is_valid():
            with transaction.atomic():
                messages.success(request, _bring_in(found, form.cleaned_data["user"], request.user))
            telling.brought_in(found, form.cleaned_data["user"], request.user)
        else:
            messages.error(request, _("Choose someone to add."))
        return redirect("group", pk)

    with transaction.atomic():
        return _change_member(request, _open(request.user, pk, manage=True, change=True), member.pk)


def _change_member(request, found, number: int):
    member, pk = get_object_or_404(found.people, pk=number), found.pk
    if member.user.looked_after:
        raise PermissionDenied  # they would be nobody's: they are deleted instead, or start to sign in
    manages = "remove" not in request.POST and request.POST.get("manager") == "1"
    if not manages and _is_needed(request, found, member):
        return redirect("group", pk)
    if "remove" in request.POST:
        member.delete()
        messages.success(
            request,
            _("%(user)s is no longer in %(group)s.") % {"user": member.user, "group": found},
        )
        return redirect("group", pk)
    member.manager = manages
    member.save()
    messages.success(request, _("Saved."))
    return redirect("group", pk)


@require_POST
def group_delete(request, pk):
    with transaction.atomic():
        found = _open(request.user, pk, manage=True, change=True)
        if kept := [member.user for member in found.people.filter(user__looked_after=True).select_related("user")]:
            messages.error(
                request,
                _("%(group)s looks after %(people)s. Let them sign in first, or delete them.")
                % {"group": found, "people": looking_after.says_who(kept)},
            )
            return redirect("group", pk)
        found.places.update(user=request.user, family=None)
        found.connections.all().delete()  # first, since MariaDB won't have them without a holder
        found.delete()
    messages.success(
        request, _("%(group)s is gone. Its collections are still with whoever owns them.") % {"group": found}
    )
    return redirect("groups")
