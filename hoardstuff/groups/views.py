from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import AddPersonForm, GroupForm, NewGroupForm
from .models import Group, Invitation


def _open(user, pk, *, manage=False) -> Group:
    """The group, for someone in it. Anyone else is told it doesn't exist."""
    group = get_object_or_404(Group, pk=pk, people__user=user)
    group.managed = group.people.filter(user=user, manager=True).exists()
    if manage and not group.managed:
        raise PermissionDenied
    return group


def _bring_in(group: Group, person, asked_by) -> str:
    """Adds a friend, or asks someone to join a family. Says what happened."""
    if group.is_family:
        group.invitations.get_or_create(user=person, defaults={"asked_by": asked_by})
        return f"{person} is asked to join {group}, on their first page."
    group.people.create(user=person)
    return f"{person} is in {group}."


def invitations_for(user):
    return user.invitations.select_related("group", "asked_by").order_by("pk")


@require_POST
def group_answer(request, pk):
    """What someone who was asked to join says to that."""
    with transaction.atomic():
        invitation = get_object_or_404(Invitation.objects.select_related("group"), group=pk, user=request.user)
        found = invitation.group
        invitation.delete()
        if joined := "yes" in request.POST:
            found.people.get_or_create(user=request.user)
    if joined:
        messages.success(request, f"You're in {found}.")
        return redirect("group", pk)
    messages.success(request, f"You didn't join {found}.")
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
        messages.success(request, f"{group} is ready. Share a collection with it from that collection's settings.")
        return redirect("group", group.pk)
    mine = Group.objects.filter(people__user=request.user).prefetch_related("people__user")
    context = {"form": form, "groups": mine, "invitations": invitations_for(request.user)}
    return render(request, "groups.html", context)


def group(request, pk):
    found = _open(request.user, pk)
    form = GroupForm(request.POST or None, instance=found, user=request.user)
    if request.method == "POST":
        if not found.managed:
            raise PermissionDenied
        if form.is_valid():
            form.save()
            messages.success(request, "Saved.")
            return redirect("group", pk)
        found.refresh_from_db()
    context = {"group": found, "form": form, "add": AddPersonForm(group=found)}
    context["people"] = found.people.select_related("user")
    context["asked"] = found.invitations.select_related("user") if found.managed else []
    return render(request, "group.html", context)


@require_POST
def group_person(request, pk):
    """Adds or asks someone, lets them manage, or takes them out. Anyone may take themselves out."""
    found = _open(request.user, pk)
    member = None
    if "member" in request.POST:
        member = get_object_or_404(found.people, pk=request.POST["member"] if request.POST["member"].isdecimal() else 0)
    leaving = member is not None and member.user_id == request.user.pk and "remove" in request.POST
    if not found.managed and not leaving:
        raise PermissionDenied
    if (asked := request.POST.get("asked", "")).isdecimal():
        found.invitations.filter(pk=asked).delete()
        messages.success(request, "Taken back.")
        return redirect("group", pk)
    if member is None:
        form = AddPersonForm(request.POST, group=found)
        if form.is_valid():
            messages.success(request, _bring_in(found, form.cleaned_data["user"], request.user))
        else:
            messages.error(request, "Choose someone to add.")
        return redirect("group", pk)

    manages = "remove" not in request.POST and request.POST.get("manager") == "1"
    if member.manager and not manages and not found.people.filter(manager=True).exclude(pk=member.pk).exists():
        messages.error(request, f"{found} needs someone who manages it. Pick another manager first, or delete it.")
        return redirect("group", pk)
    if "remove" in request.POST:
        member.delete()
        messages.success(request, f"You left {found}." if leaving else f"{member.user} is no longer in {found}.")
        return redirect("groups") if leaving else redirect("group", pk)
    member.manager = manages
    member.save()
    messages.success(request, "Saved.")
    return redirect("group", pk)


@require_POST
def group_delete(request, pk):
    found = _open(request.user, pk, manage=True)
    with transaction.atomic():
        found.places.update(user=request.user, family=None)
        found.connections.all().delete()  # first, since MariaDB won't have them without a holder
        found.delete()
    messages.success(request, f"{found} is gone. Its collections are still with whoever owns them.")
    return redirect("groups")
