"""Removing things, and the pages with what was removed."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff import siteconfig
from hoardstuff.asked import page_of
from hoardstuff.together import held

from . import history, private, removing
from .access import open_to_change
from .models import Action, Collection, Item
from .removing import Removed, RemoveForm, open_removed
from .statistics import money

PER_PAGE = 60


def item_remove(request, pk):
    """Asks what happened to a thing, and takes it off the shelf. For one that was let go, changes what was said."""
    if Item.objects.filter(pk=pk).exists():
        thing = open_to_change(request.user, pk)
    else:
        thing = open_removed(request.user, pk)
        if thing.binned_at:
            raise Http404
        if not thing.can_change(request.user):
            raise PermissionDenied
    form = RemoveForm(request.POST or None, item=thing, user=request.user)
    if form.is_valid():
        with history.doing(request.user, Action.Kind.REMOVE, thing) as done:
            gone = form.save(by=request.user)
        if gone.binned_at:
            history.tell(
                request,
                _("%(called)s is in the bin for %(days)s days.") % {"called": gone.called, "days": removing.KEPT.days},
                done,
            )
        else:
            history.tell(
                request,
                _("%(called)s is marked as %(gone)s.")
                % {"called": gone.called, "gone": gone.get_gone_display().lower()},
                done,
            )
        return (
            redirect("let_go") if form.initial["why"] != removing.BIN else redirect("collection", thing.collection_id)
        )
    return render(request, "item_remove.html", {"form": form, "item": thing, "shelf": thing.collection})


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
    thing = open_removed(request.user, pk)
    if not thing.can_change(request.user):
        raise PermissionDenied
    with history.doing(request.user, Action.Kind.BACK, thing) as done:
        removing.put_back(thing)
    if thing.gone:
        history.tell(
            request,
            _("%(called)s is out of the bin, and still marked as %(gone)s.")
            % {"called": thing.called, "gone": thing.get_gone_display().lower()},
            done,
        )
        return redirect("let_go")
    history.tell(
        request,
        _("%(called)s is back in %(collection)s.") % {"called": thing.called, "collection": thing.collection},
        done,
    )
    return redirect("item", pk)


@require_POST
def item_delete(request, pk):
    """For good, and only from the bin."""
    thing = open_removed(request.user, pk)
    if not removing.may_delete(thing, request.user):
        raise PermissionDenied
    with transaction.atomic():
        history.hold(thing)  # nobody put it back just now
        thing.delete()
    messages.success(request, _("%(called)s is deleted for good.") % {"called": thing.called})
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
