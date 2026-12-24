"""The page where someone leaves a collection, or fetches what they left in one."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _

from .models import Collection
from .parting import PartingForm, groups_showing, things_of


def collection_leave(request, pk):
    """For whoever it is shared with, and for someone who can't see it any more and still has things in it."""
    shelf = get_object_or_404(Collection.objects.with_people(), pk=pk)
    role = shelf.role_of(request.user)
    if role == "owner":
        raise PermissionDenied
    if role is None and not things_of(request.user, shelf).exists():
        raise Http404
    groups = groups_showing(shelf, request.user)
    # Someone in a group leaves that instead. Until they have, nothing here would change what they see.
    answers = request.POST if request.method == "POST" else None
    form = None if groups else PartingForm(answers, person=request.user, shelves=[shelf], may_stay=bool(role))
    if form and form.is_valid():
        with transaction.atomic():
            shelf.memberships.filter(user=request.user).delete()
            told = form.take()
        left = _("You left %(name)s.") % {"name": shelf.name} if role else ""
        messages.success(request, f"{left} {told}".strip())
        return redirect("home")
    return render(request, "collection_leave.html", {"shelf": shelf, "role": role, "groups": groups, "form": form})
