"""Starting a collection, and what its owner sets: its looks, who can see it, and its public link."""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from hoardstuff import asked, public_links
from hoardstuff.actions import Refused
from hoardstuff.groups.models import Group
from hoardstuff.scans import waiting

from . import collecting, collection_actions, looks
from .access import open_collection
from .forms import CollectionForm, ShareForm
from .models import Collection, Membership
from .wording import counted, said


def collection_new(request):
    start = {"wall": collecting.next_wall(request.user)}
    kinds = collecting.offered_to(request.user)
    if kind := next((kind for kind in kinds if kind.slug == request.GET.get("type")), None):
        start |= {"type": kind, "name": said(kind.name, kind)}
    groups = Group.objects.filter(people__user=request.user)

    def fill(shelf, offered) -> CollectionForm:
        return CollectionForm(request.POST or None, instance=shelf, initial=start, kinds=offered, groups=groups)

    if request.method == "POST":
        try:
            did = collection_actions.start(request.user, fill)
        except Refused as no:
            form = no.form
        else:
            return redirect(waiting.back_to(request.GET) or reverse("item_find", args=[did.thing.pk]))
    else:
        form = fill(Collection(owner=request.user), kinds)
    about = {"form": form, "walls": looks.WALLS, "kinds": kinds, "none": not kinds}
    return render(request, "collection_form.html", about)


def collection_settings(request, pk):
    shelf = open_collection(request.user, pk, "owner")
    if request.method == "POST":
        try:
            did = collection_actions.change(request.user, pk, lambda now: CollectionForm(request.POST, instance=now))
        except Refused as no:
            form = no.form
        else:
            messages.success(request, did.says)
            return redirect("collection", pk)
    else:
        form = CollectionForm(instance=shelf)
    return render(
        request,
        "collection_form.html",
        {"form": form, "shelf": shelf, "walls": looks.WALLS, "share": ShareForm(collection=shelf),
         "roles": Membership.Role.choices, "total": shelf.items.count(), "others": _left_by_others(shelf).count(),
         **public_links.shown(request, shelf, "public")},
    )  # fmt: skip


def _left_by_others(shelf):
    return shelf.items.exclude(owner=None).exclude(owner=shelf.owner_id)


def _stranded(shelf) -> str:
    """Says when things are left in a collection their owners can't see any more."""
    shelf = Collection.objects.with_people().get(pk=shelf.pk)
    count = _left_by_others(shelf).exclude(owner__in=shelf.roles).count()
    if not count:
        return ""
    return " " + ngettext(
        "%(things)s in it still belongs to someone who can't.",
        "%(things)s in it still belong to someone who can't.",
        count,
    ) % {"things": counted(shelf.type, count)}


@require_POST
def collection_sharing(request, pk):
    shelf = open_collection(request.user, pk, "owner")
    if member := request.POST.get("member"):
        membership = get_object_or_404(shelf.memberships, pk=asked.number(member))
        if "remove" in request.POST:
            who = membership.group or membership.user
            membership.delete()
            messages.success(
                request,
                _("%(who)s can't see this collection any more.") % {"who": who} + _stranded(shelf),
            )
        elif request.POST.get("role") in Membership.Role.values:
            membership.role = request.POST["role"]
            membership.save()
            messages.success(request, _("Saved."))
    else:
        form = ShareForm(request.POST, collection=shelf)
        if form.is_valid():
            messages.success(request, _("Shared with %(who)s.") % {"who": form.save(shelf)})
        else:
            messages.error(request, _("Choose who to share with."))
    return redirect("collection_settings", pk)


@require_POST
def collection_public(request, pk):
    shelf = open_collection(request.user, pk, "owner")
    public_links.change(request, shelf)
    return redirect("collection_settings", pk)


@require_POST
def collection_delete(request, pk):
    shelf = open_collection(request.user, pk, "owner")
    if request.POST.get("confirm", "").strip() != shelf.name:
        messages.error(request, _("Type the collection's name to remove it."))
        return redirect("collection_settings", pk)
    messages.success(request, collection_actions.put_in_bin(request.user, pk).says)
    return redirect("home")
