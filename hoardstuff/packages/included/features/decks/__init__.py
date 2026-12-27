"""Decks of the cards in a collection."""

from hoardstuff.plugins.features import Away, Bundle, Feature, Here, Shelf, Shown, Thing, _, gettext_lazy, page

from .deck import PARTS, Deck, game_of
from .form import DeckForm
from .games import COMMANDER, Game, cards, tidy

SHOWN = 100  # cards to pick from


def names(bundles) -> str:
    return ", ".join(dict.fromkeys(str(bundle) for bundle in bundles))


class Decks(Feature):
    views = {"decks": gettext_lazy("Decks")}
    words = {
        "deck": {
            "one": gettext_lazy("Deck"),
            "many": gettext_lazy("Decks"),
            "inside": gettext_lazy("In the deck %(name)s"),
            "none": gettext_lazy("In no deck"),
            "start": gettext_lazy("Start a deck"),
            "choose": gettext_lazy("These go in the deck"),
            "also": gettext_lazy("and in the deck"),
            "put_here": gettext_lazy("Put the one here in the deck"),
            "all_in": gettext_lazy("Every copy of %(thing)s is in this deck already."),
            "parts": PARTS,
        }
    }

    def takes(self, kind, data, about):
        return tidy(data, about)

    def size(self, here, bundle, rows):
        return Deck(here, bundle, rows).counted

    def part_for(self, here, bundle, thing):
        return game_of(here, bundle).part_for(str(thing.data.get("kind") or ""))

    def view(self, here, key):
        bundles = here.bundles("deck")
        inside = here.inside_all(bundles)
        return Shown("decks.html", {"decks": [Deck(here, bundle, inside[bundle.n]) for bundle in bundles]})

    # ---- one deck

    @page("<n>/")
    def one(self, here: Here, n: int):
        deck = self._deck(here, n)
        can = deck.bundle.can_change
        others = [other for other in here.bundles("deck", can_change=True) if other != deck.bundle] if can else []
        parts = [(part, PARTS[part]) for part in deck.game.parts]
        context = {"deck": deck, "can_change": can, "others": others, "parts": parts}
        return Shown("deck.html", context | {"pictures": here.asked.get("view") == "pictures"}, str(deck), wide=True)

    def _deck(self, here: Here, n: int, *, change: bool = False) -> Deck:
        bundle = here.bundle("deck", n, change=change)
        return Deck(here, bundle, here.inside(bundle))

    @page("new/")
    def new(self, here: Here):
        if not here.shelf.can_add:
            raise here.not_there()
        return self._form(here, None)

    @page("<n>/edit/")
    def edit(self, here: Here, n: int):
        return self._form(here, here.bundle("deck", n, change=True))

    def _form(self, here: Here, bundle: Bundle | None):
        """Starts a deck, or changes what is said about one."""
        now = bundle.data.get("game", "") if bundle else ""
        games = self._games(here.shelf, now)
        if like := here.number("like"):  # started from the page of a card
            now = here.thing(like).maker or now
        asked = here.posted.get("game") or here.asked.get("game")
        name = asked if asked in games else now if now in games else games[0]
        form = DeckForm(here.posted if here.is_form else None, here, bundle, Game(name, here.shelf.about(name)))
        if here.is_form and form.is_valid():
            if bundle:
                here.change(bundle, **form.told())
                here.say(_("Saved."))
            elif here.is_full("deck"):
                here.complain(_("This collection has as many decks as there can be."))
                return Away(here.view_address("decks"))
            else:
                bundle = here.start("deck", **form.told())
                here.say(_("The deck is there. Now put cards in it."))
            return Away(bundle.href)
        context = {"form": form, "deck": bundle, "games": games, "game": name}
        return Shown("form.html", context, bundle.name if bundle else _("Start a deck"))

    def _games(self, shelf: Shelf, now: str) -> list[str]:
        """The games a deck can be for, the one with the most cards here first."""
        return [game for game in dict.fromkeys([*shelf.makers(), *shelf.known(), now]) if game]

    # ---- what is in it

    def _put(self, here: Here, bundle: Bundle, thing: Thing, count: int, part: str = "", **more) -> int:
        return here.put(bundle, thing, count, part or self.part_for(here, bundle, thing), **more)

    @page("<n>/fill/")
    def fill(self, here: Here, n: int):
        """Puts cards in a deck that are in the collection already: the ticked ones, each as often as it says."""
        bundle = here.bundle("deck", n, change=True)
        if here.is_form:
            ticked = here.things(among=here.numbers("item"), can_change=True)
            put = sum(
                self._put(here, bundle, thing, here.how_many(f"count-{thing.n}"), from_others=True) for thing in ticked
            )
            if put:
                here.say(_("%(cards)s put in %(deck)s.") % {"cards": cards(put), "deck": bundle})
                return Away(bundle.href)
            here.complain(_("Tick what to put in the deck."))
        query = here.asked.get("q", "").strip()
        loose = "loose" in here.asked or "find" not in here.asked
        things = here.things(query, maker=bundle.data.get("game", ""), can_change=True)
        here.rows_of(things)
        found = []
        for thing in things:
            already = sum(row.count for row in thing.rows if row.bundle == bundle)
            can_go = thing.copies - already
            if thing.free if loose else can_go:
                others = names(row.bundle for row in thing.rows if row.bundle != bundle)
                found.append({"thing": thing, "already": already, "others": others, "can_go": can_go})
        context = {"deck": self._deck(here, n), "query": query, "loose": loose, "found": found[:SHOWN]}
        title = _("Put cards in %(deck)s") % {"deck": bundle}
        return Shown("fill.html", context | {"more": max(0, len(found) - SHOWN), "title": title}, title, wide=True)

    @page("<n>/change/", post=True)
    def change(self, here: Here, n: int):
        """One more or one fewer of a card, out of the deck, to another part of it, or to another deck."""
        deck = self._deck(here, n, change=True)
        bundle = deck.bundle
        row = here.row(bundle, here.number("row"), change=True)
        thing = row.thing
        said = {"card": thing.called, "deck": bundle}
        if "more" in here.posted:
            if not here.put(bundle, thing, 1, row.part, alike=True):
                here.complain(self._no_more(here, bundle, thing))
        elif "fewer" in here.posted:
            here.take_out(row, 1)
        elif "out" in here.posted:
            here.take_out(row)
            here.say(_("%(card)s is out of %(deck)s.") % said)
        elif part := here.posted.get("part"):
            if part not in deck.game.parts:
                raise here.not_there()
            # A deck has one of its commander, however many copies are in it.
            here.shift(row, part, 1 if part == COMMANDER else None)
        elif to := here.number("to"):
            other = here.bundle("deck", to, change=True)
            self._put(here, other, thing, here.take_out(row))
            here.say(_("%(card)s is in %(deck)s now.") % (said | {"deck": other}))
        still = next((one.n for one in here.inside(bundle) if one.thing == thing), None)
        view = "?view=pictures" if here.posted.get("view") == "pictures" else ""
        return Away(f"{bundle.href}{view}{f'#card-{still}' if still else ''}")

    def _no_more(self, here: Here, bundle: Bundle, thing: Thing) -> str:
        here.rows_of([thing])
        others = names(row.bundle for row in thing.rows if row.bundle != bundle)
        says = _("You have no more of %(card)s that is in no deck.") % {"card": thing.called}
        return f"{says} {_('The others are in %(decks)s.') % {'decks': others}}" if others else says

    @page("<n>/delete/", post=True)
    def delete(self, here: Here, n: int):
        """Takes a deck apart. With `keep` it stays, without cards."""
        bundle = here.bundle("deck", n, change=True)
        if "keep" in here.posted:
            here.empty(bundle)
            here.say(_("%(deck)s is empty now. Its cards are still in your collection.") % {"deck": bundle})
            return Away(bundle.href)
        here.say(_("%(deck)s is gone. Its cards are still in your collection.") % {"deck": bundle})
        here.delete(bundle)
        return Away(here.view_address("decks"))
