"""Adding cards to a collection and to a deck in one go. The deck that someone is filling is remembered while they work
through a pile, and every form on the page names it, so that no card ends up in a deck that the page didn't show."""

from hoardstuff.asked import number

from . import keeping, showing
from .models import Deck


def _among(decks, pk) -> Deck | None:
    return next((deck for deck in decks if deck.pk == number(str(pk or ""))), None)


def filling(request, shelf, decks) -> Deck | None:
    """The deck that the page where cards are added is for."""
    key = f"adding-deck-{shelf.pk}"
    if "deck" in request.GET:
        request.session[key] = request.GET["deck"]
    return _among(decks, request.session.get(key))


def named(request, shelf) -> Deck | None:
    """The deck that a form names."""
    wanted = request.POST.get("deck") or request.GET.get("deck")
    return _among(keeping.open_decks(shelf, request.user), wanted) if wanted else None


def put_new(request, card, count: int) -> Deck | None:
    """Puts what was just added in the deck that the form names, and gives that deck with how many it has now."""
    if card.box_id or not (deck := named(request, card.collection)) or not card.can_change(request.user):
        return None
    return showing.counted(deck) if keeping.put(deck, card, count) else None
