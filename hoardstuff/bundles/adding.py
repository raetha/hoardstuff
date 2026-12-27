"""Adding things to a collection and to a bundle, such as a deck, in one go. The one that someone is filling is
remembered while they work through a pile, and every form on the page names it, so that nothing ends up in one that the
page didn't show."""

from hoardstuff.asked import number
from hoardstuff.plugins import running

from . import keeping, kinds, showing


def open_to(shelf, user) -> list:
    """Everything in a collection that this person can put things in."""
    return [bundle for kind in kinds.holding() for bundle in keeping.open_to(kind, shelf, user)]


def _among(bundles, pk):
    return next((bundle for bundle in bundles if bundle.pk == number(str(pk or ""))), None)


def filling(request, shelf, bundles):
    """The one that the page where things are added is for."""
    key = f"adding-into-{shelf.pk}"
    if "into" in request.GET:
        request.session[key] = request.GET["into"]
    return _among(bundles, request.session.get(key))


def named(request, shelf):
    """The one that a form names."""
    wanted = request.POST.get("into") or request.GET.get("into")
    return _among(open_to(shelf, request.user), wanted) if wanted else None


def put_new(request, item, count: int):
    """Puts what was just added in the one that the form names, and gives that one with how many it has now."""
    if item.box_id or not (bundle := named(request, item.collection)) or not item.can_change(request.user):
        return None
    put = keeping.put(bundle, item, count, running.part_for(request, bundle, item))
    return showing.counted(request, bundle) if put else None
