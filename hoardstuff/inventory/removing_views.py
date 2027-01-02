"""Removing things, and the pages with what was removed."""

from django.contrib import messages
from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff import siteconfig
from hoardstuff.actions import Refused
from hoardstuff.asked import page_of
from hoardstuff.together import held

from . import actions, history, private, removing
from .models import Collection, Item
from .removing import Removed, RemoveForm
from .statistics import money

PER_PAGE = 60


def item_remove(request, pk):
    """Asks what happened to a thing, and takes it off the shelf. For one that was let go, changes what was said."""

    def fill(thing) -> RemoveForm:
        return RemoveForm(request.POST or None, item=thing, user=request.user)

    form, was_here = None, Item.objects.filter(pk=pk).exists()
    if request.POST:
        try:
            did = actions.remove(request.user, pk, fill)
        except Refused as no:
            form = no.form
        else:
            history.tell(request, did.says, did.done)
            return redirect("collection", did.thing.collection_id) if was_here else redirect("let_go")
    form = form or fill(actions.to_remove(request.user, pk))
    return render(request, "item_remove.html", {"form": form, "item": form.item, "shelf": form.item.collection})


def bin_page(request):
    seen = Removed(request.user)
    page = page_of(request, seen.binned(), PER_PAGE)
    shelves = seen.collections()
    for thing in [*page, *shelves]:
        thing.until = removing.until(thing)
    for shelf in shelves:
        shelf.total = shelf.items.count()
    context = {"page": page, "shelves": shelves, "days": removing.KEPT.days}
    return render(request, "removed.html", context)


def let_go_page(request):
    seen = Removed(request.user)
    found = seen.let_go()
    page = page_of(request, found, PER_PAGE)
    seen.shown(page)
    # What a friend got for theirs isn't this person's money, also when they manage the collection.
    ours = private.belonging_to(request.user) | Q(owner=None, collection__joint=True)
    got = found.filter(ours).order_by().aggregate(got=Sum("gone_for"))["got"]
    return render(
        request, "removed.html", {"page": page, "let_go": True, "got": got and money(got, siteconfig.get("currency"))}
    )


@require_POST
def item_put_back(request, pk):
    did = actions.put_back(request.user, pk)
    history.tell(request, did.says, did.done)
    return redirect("let_go") if did.thing.gone else redirect("item", pk)


@require_POST
def item_delete(request, pk):
    messages.success(request, actions.delete(request.user, pk).says)
    return redirect("bin")


def _binned_shelf(user, pk) -> Collection:
    """Held, so that it can't be put back and deleted at once."""
    return get_object_or_404(held(Collection.everything.filter(owner=user, binned_at__isnull=False)), pk=pk)


@require_POST
def collection_put_back(request, pk):
    with transaction.atomic():
        shelf = _binned_shelf(request.user, pk)
        removing.put_back(shelf)
    messages.success(request, _("%(shelf)s is back, and shared as it was.") % {"shelf": shelf})
    return redirect("collection", pk)


@require_POST
def collection_erase(request, pk):
    with transaction.atomic():
        shelf = _binned_shelf(request.user, pk)
        shelf.delete()
    messages.success(request, _("%(shelf)s is deleted for good.") % {"shelf": shelf})
    return redirect("bin")
