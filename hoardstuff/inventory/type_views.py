"""The pages of collection types: which there are, what each keeps, and making one."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff.accounts.access import admin_required
from hoardstuff.market import catalog

from . import collecting
from .forms import OwnFieldsForm, TypeForm
from .models import CollectionType, PersonalType


def types(request):
    """The types this person has something to do with. Every type is offered where a collection is started."""
    kinds = collecting.types_of(request.user)
    for kind in kinds:
        kind.editable = kind.can_edit(request.user)
    return render(request, "types.html", {"types": kinds})


@admin_required
def server_types(request):
    """Which types new collections on this server can have."""
    if request.method == "POST":
        was = set(catalog.turned_off_for_offered())
        collecting.offer(set(request.POST.getlist("offered")), set(request.POST.getlist("shown")))
        messages.success(request, _("Saved."))
        if off := [name for name in catalog.turned_off_for_offered() if name not in was]:
            said = _("These go with what you ticked and are turned off: %s. You can turn them on in the marketplace.")
            messages.info(request, said % ", ".join(off))
        return redirect("server_types")
    return render(request, "server_types.html", {"types": collecting.everything()})


def type_fields(request, pk):
    """What a type keeps, and the fields this person adds to it for their own collections."""
    kind = get_object_or_404(CollectionType, pk=pk)
    personal = PersonalType.objects.filter(user=request.user, type=kind).first()
    form = OwnFieldsForm(request.POST or None, instance=personal or PersonalType(user=request.user, type=kind))
    if form.is_valid():
        form.save()
        messages.success(request, _("Your fields are saved."))
        return redirect("types")
    context = {"form": form, "kind": kind, "rows": form.field_rows(), "kinds": form.KINDS}
    return render(request, "type_fields.html", context)


def type_edit(request, pk=None):
    kind = get_object_or_404(CollectionType, pk=pk) if pk else CollectionType(created_by=request.user)
    if pk and not kind.can_edit(request.user):
        raise PermissionDenied
    form = TypeForm(request.POST or None, instance=kind)
    if form.is_valid():
        form.save()
        messages.success(request, _("%(name)s saved.") % {"name": kind.name})
        return redirect("types")
    context = {"form": form, "kind": kind, "rows": form.field_rows(), "kinds": TypeForm.KINDS}
    context["in_use"] = bool(pk) and kind.collections(manager="everything").exists()
    return render(request, "type_form.html", context)


@require_POST
def type_delete(request, pk):
    kind = get_object_or_404(CollectionType, pk=pk)
    if not kind.can_edit(request.user):
        raise PermissionDenied
    if kind.collections(manager="everything").exists():
        messages.error(
            request,
            _("%(name)s is used by a collection, perhaps one in the bin, so it can't be deleted.")
            % {"name": kind.name},
        )
        return redirect("type_edit", pk)
    kind.delete()
    messages.success(request, _("%(name)s deleted.") % {"name": kind.name})
    return redirect("types")
