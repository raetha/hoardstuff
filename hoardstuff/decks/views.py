"""The pages of decks. Every one gets its deck through _open or _open_to_change."""

from collections import Counter

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from hoardstuff import card_games, popups
from hoardstuff.asked import how_many, number, numbers
from hoardstuff.bundles import keeping as bundles
from hoardstuff.bundles.kinds import DECK
from hoardstuff.bundles.models import Bundle, Inside
from hoardstuff.inventory import copies, looks
from hoardstuff.inventory.access import open_collection, open_to_change
from hoardstuff.inventory.models import ADDS
from hoardstuff.inventory.places import Places
from hoardstuff.inventory.searching import matching
from hoardstuff.lending import loans

from . import keeping, showing
from .forms import DeckForm
from .keeping import COMMANDER

SHOWN = 100  # cards to pick from


def _shelf(request, pk: int, *roles: str):
    shelf = open_collection(request.user, pk, *roles)
    if not keeping.has_decks(shelf):
        raise Http404
    return shelf


def _open(request, pk: int, deck: int, *roles: str):
    shelf = _shelf(request, pk, *roles)
    found = get_object_or_404(bundles.of_kind(DECK, shelf).select_related("owner", "place"), pk=deck)
    found.collection = shelf
    return found


def _open_to_change(request, pk: int, deck: int):
    found = _open(request, pk, deck, *ADDS)
    if not bundles.can_change(found, request.user):
        raise PermissionDenied
    return found


def _to(deck, view: str = "", at: int | None = None):
    page = reverse("deck", args=[deck.collection_id, deck.pk])
    return redirect(f"{page}{'?view=pictures' if view == 'pictures' else ''}{f'#card-{at}' if at else ''}")


def _cards(total: int) -> str:
    return ngettext("%(total)s card", "%(total)s cards", total) % {"total": total}


def one(request, pk, deck):
    found = _open(request, pk, deck)
    shelf, rows = found.collection, bundles.inside_of(found)
    cards, can = {row.item_id: row.item for row in rows}, bundles.can_change(found, request.user)
    loans.tell(request.user, *cards.values())
    bundles.tell(*cards.values())
    showing.tell_size(found, rows)
    boards = [(part, showing.PARTS[part]) for part in keeping.rules(found).parts]
    for row in rows:
        row.can_change = can and row.item.can_change(request.user)
        row.others = [(value, label) for value, label in boards if value != row.part]
    places = Places(request.user)
    places.tell(found)
    pictures = request.GET.get("view") == "pictures"
    others = [other for other in keeping.open_decks(shelf, request.user) if other.pk != found.pk] if can else []
    context = {
        "deck": found, "shelf": shelf, "wall_style": looks.wall_style(shelf.wall),
        "groups": showing.groups_of(found, rows), "kinds": showing.kinds_of(found, rows),
        "can_change": can, "others": others, "pictures": pictures, "several": len(shelf.people) > 1,
    }  # fmt: skip
    return render(request, "deck.html", context)


def _games(shelf) -> list[str]:
    """The games a deck can be for, the one with the most cards here first."""
    here = shelf.items.exclude(maker="").order_by().values_list("maker").annotate(n=Count("pk"))
    many = Counter(dict(here))
    return list(dict.fromkeys([*(game for game, _n in many.most_common()), *card_games.GAMES]))


def edit(request, pk, deck=None):
    """Starts a deck, or changes what is said about one."""
    if deck:
        found = _open_to_change(request, pk, deck)
        shelf = found.collection
    else:
        shelf = _shelf(request, pk, *ADDS)
        found = Bundle(collection=shelf, plugin=DECK.plugin, kind=DECK.key, owner=request.user)
    known, name = _games(shelf), found.name
    known = list(dict.fromkeys([*known, found.says("game")])) if found.says("game") else known
    asked = request.POST.get("game") or request.GET.get("game")
    game = asked if asked in known else found.says("game") or known[0]
    form = DeckForm(request.POST or None, deck=found, game=game, seen=Places(request.user))
    if request.method == "POST" and form.is_valid():
        if not deck and bundles.of_kind(DECK, shelf).count() >= DECK.most:
            messages.error(request, _("A collection can have up to %(most)s decks.") % {"most": DECK.most})
            return redirect(f"{reverse('collection', args=[pk])}?view=decks")
        form.save()
        messages.success(request, _("Saved.") if deck else _("The deck is there. Now put cards in it."))
        return _to(found)
    context = {
        "form": form, "shelf": shelf, "deck": found if deck else None, "name": name, "games": known, "game": game,
    }  # fmt: skip
    return render(request, "deck_form.html", context)


def fill(request, pk, deck):
    """Puts cards in a deck that are in the collection already: the ticked ones, each as often as it says."""
    found = _open_to_change(request, pk, deck)
    shelf, user = found.collection, request.user
    query, asked = request.GET.get("q", "").strip(), "find" in request.GET
    loose = "loose" in request.GET or not asked
    if request.method == "POST":
        ticked = {number(pk) for pk in request.POST.getlist("item")}
        put = 0
        for card in shelf.items.filter(pk__in=ticked - {0}).select_related("owner"):
            card.collection = shelf
            if card.can_change(user):
                many = how_many(request.POST.get(f"count-{card.pk}"), copies.MOST)
                put += keeping.put(found, card, many, from_others=True)
        if put:
            messages.success(request, _("%(cards)s put in %(deck)s.") % {"cards": _cards(put), "deck": found})
            return _to(found)
        messages.error(request, _("Tick what to put in the deck."))
    items = shelf.items.select_related("owner")
    if found.says("game"):
        items = items.filter(maker=found.says("game"))
    items = matching(items, query, Places(user), [shelf]).order_by("sort_title", "series_place", "pk")
    cards = []
    for card in items:
        card.collection = shelf
        if card.can_change(user):
            cards.append(card)
    bundles.tell(*cards)
    for card in cards:
        card.elsewhere_in = list(dict.fromkeys(row.bundle for row in card.bundled if row.bundle_id != found.pk))
        card.in_this = sum(row.count for row in card.bundled if row.bundle_id == found.pk)
        card.can_go = card.copies - card.in_this
    cards = [card for card in cards if (card.free if loose else card.can_go)]
    showing.counted(found)
    context = {
        "deck": found, "shelf": shelf, "query": query, "loose": loose, "found": cards[:SHOWN],
        "more": max(0, len(cards) - SHOWN),
    }  # fmt: skip
    return render(request, "deck_fill.html", context)


@require_POST
def put(request, pk, deck):
    """Puts a card that is here already in the deck that someone is scanning cards into."""
    found = _open_to_change(request, pk, deck)
    card = open_to_change(request.user, number(request.POST.get("item")))
    many = keeping.put_any(found, card, how_many(request.POST.get("copies"), copies.MOST), from_others=True)
    if many:
        messages.success(request, _("%(card)s is in %(deck)s now.") % {"card": card.called, "deck": found})
    else:
        messages.error(request, _("Every copy of %(card)s is in this deck already.") % {"card": card.called})
    after = redirect("item_find", pk)
    return (
        popups.says(after, "_added.html", {"item": card, "deck": showing.counted(found), "put": True})
        if many
        else after
    )


@require_POST
def change(request, pk, deck):
    """One more or one fewer of a card, out of the deck, to another part of it, or to another deck."""
    found = _open_to_change(request, pk, deck)
    row = get_object_or_404(found.inside.here().select_related("item__owner"), pk=number(request.POST.get("row")))
    row.bundle, row.item.collection = found, found.collection
    card, view = row.item, request.POST.get("view", "")
    if not card.can_change(request.user):
        raise PermissionDenied
    if "more" in request.POST:
        if not keeping.put_any(found, card, 1, row.part):
            bundles.tell(card)
            others = ", ".join(dict.fromkeys(str(one.bundle) for one in card.bundled if one.bundle_id != found.pk))
            says = _("You have no more of %(card)s that is in no deck.") % {"card": card.called}
            if others:
                says += " " + _("The others are in %(decks)s.") % {"decks": others}
            messages.error(request, says)
    elif "fewer" in request.POST:
        bundles.take_out(row, 1)
    elif "out" in request.POST:
        bundles.take_out(row)
        messages.success(request, _("%(card)s is out of %(deck)s.") % {"card": card.called, "deck": found})
    elif part := request.POST.get("part"):
        if part not in keeping.rules(found).parts:
            raise Http404
        # A deck has one of its commander, however many copies are in it.
        bundles.shift(row, part, 1 if part == COMMANDER else None)
    elif to := request.POST.get("to"):
        other = _open_to_change(request, pk, number(to))
        keeping.put(other, card, bundles.take_out(row))
        messages.success(request, _("%(card)s is in %(deck)s now.") % {"card": card.called, "deck": other})
    still = found.inside.filter(item=card).order_by("pk").first()
    return _to(found, view, still.pk if still else None)


@require_POST
def delete(request, pk, deck):
    """Takes a deck apart. With `keep` it stays, without cards."""
    found = _open_to_change(request, pk, deck)
    if "keep" in request.POST:
        found.inside.all().delete()
        messages.success(request, _("%(deck)s is empty now. Its cards are still in your collection.") % {"deck": found})
        return _to(found)
    found.delete()
    messages.success(request, _("%(deck)s is gone. Its cards are still in your collection.") % {"deck": found})
    return redirect(f"{reverse('collection', args=[pk])}?view=decks")


@require_POST
def item_decks(request, pk):
    """From a card's own page: puts it in a deck, or takes it out of one."""
    card = open_to_change(request.user, pk)
    shelf = _shelf(request, card.collection_id)
    if out := numbers(request.POST.getlist("out")):
        # Several, when copies from more than one place are in one deck.
        its = Q(item=card) | (Q(item__card_key=card.card_key, item__collection=shelf) if card.card_key else Q())
        rows = list(Inside.objects.here().filter(its, pk__in=out).select_related("bundle__owner", "item__owner"))
        if not rows:
            raise Http404
        for row in rows:
            row.bundle.collection = row.item.collection = shelf
            if not bundles.can_change(row.bundle, request.user) or not row.item.can_change(request.user):
                raise PermissionDenied
        for row in rows:
            bundles.take_out(row)
        messages.success(request, _("%(card)s is out of %(deck)s.") % {"card": card.called, "deck": row.bundle})
        return redirect("item", pk)
    deck = _open_to_change(request, shelf.pk, number(request.POST.get("deck")))
    if keeping.put_any(deck, card, how_many(request.POST.get("count"), copies.MOST), from_others=True):
        messages.success(request, _("%(card)s is in %(deck)s now.") % {"card": card.called, "deck": deck})
    else:
        messages.error(request, _("Every copy of %(card)s is in this deck already.") % {"card": card.called})
    return redirect("item", pk)
