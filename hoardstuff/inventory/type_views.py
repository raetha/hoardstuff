"""The pages of collection types: which there are, what each keeps, and making one."""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from hoardstuff.actions import Refused

from . import collecting, type_actions
from .forms import OwnFieldsForm, TypeForm
from .models import CollectionType


def types(request):
    """The types this person has something to do with. Every type is offered where a collection is started."""
    kinds = collecting.types_of(request.user)
    for kind in kinds:
        kind.editable = kind.can_edit(request.user)
    return render(request, "types.html", {"types": kinds})


def type_fields(request, pk):
    """What a type keeps, and the fields this person adds to it for their own collections."""
    kind = get_object_or_404(CollectionType, pk=pk)
    form = OwnFieldsForm(instance=type_actions.theirs(request.user, kind))
    if request.method == "POST":
        try:
            did = type_actions.add_fields(request.user, pk, lambda mine: OwnFieldsForm(request.POST, instance=mine))
        except Refused as no:
            form = no.form
        else:
            messages.success(request, did.says)
            return redirect("types")
    context = {"form": form, "kind": kind, "rows": form.field_rows(), "kinds": form.KINDS}
    return render(request, "type_fields.html", context)


def type_edit(request, pk=None):
    """With `start` in the address, someone came here to start a collection, and goes on with that."""
    kind = type_actions.open_type(request.user, pk) if pk else CollectionType(created_by=request.user)
    form = TypeForm(instance=kind)
    if request.method == "POST":
        try:
            did = type_actions.save(request.user, pk, lambda now: TypeForm(request.POST, instance=now))
        except Refused as no:
            form = no.form
        else:
            messages.success(request, did.says)
            if not pk and "start" in request.GET:
                return redirect(reverse("collection_new", query={"type": did.thing.slug}))
            return redirect("types")
    context = {"form": form, "kind": kind, "rows": form.field_rows(), "kinds": TypeForm.KINDS}
    context["in_use"] = bool(pk) and kind.collections(manager="everything").exists()
    return render(request, "type_form.html", context)


@require_POST
def type_delete(request, pk):
    try:
        did = type_actions.delete(request.user, pk)
    except Refused as no:
        messages.error(request, no.says)
        return redirect("type_edit", pk)
    messages.success(request, did.says)
    return redirect("types")
