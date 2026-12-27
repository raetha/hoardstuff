"""A deck with what is in it, for the pages that show it."""

from functools import cached_property

from hoardstuff.plugins.features import Bundle, Here, Row, _, gettext_lazy, said, text_on

from .games import COMMANDER, EXTRA, MAIN, SIDE, Game

FANNED = 5  # cards to show of a deck beside its name
PARTS = {
    COMMANDER: gettext_lazy("Commander"),
    MAIN: gettext_lazy("Main deck"),
    EXTRA: gettext_lazy("Extra deck"),
    SIDE: gettext_lazy("Sideboard"),
}


def game_of(here: Here, bundle: Bundle) -> Game:
    name = bundle.data.get("game", "")
    return Game(name, here.shelf.about(name))


class Deck:
    def __init__(self, here: Here, bundle: Bundle, rows: list[Row]):
        self.here, self.bundle, self.rows = here, bundle, rows
        self.data, self.game = bundle.data, game_of(here, bundle)

    def __str__(self):
        return self.bundle.name

    @property
    def href(self) -> str:
        return self.bundle.href

    def _count(self, *parts: str) -> int:
        return sum(row.count for row in self.rows if row.part in parts)

    @property
    def counted(self) -> str:
        """How many cards one plays with, every copy of them."""
        return self.game.count(self.data.get("format", ""), self._count(COMMANDER, MAIN))

    @property
    def beside(self) -> list[dict]:
        """How many are next to it."""
        return [{"name": PARTS[part], "total": many} for part in (EXTRA, SIDE) if (many := self._count(part))]

    @property
    def type_name(self) -> str:
        return self.game.type_name(self.data.get("format", ""), self.data.get("format_name", ""))

    @cached_property
    def colors(self) -> list[str]:
        """What someone said, or else what its commander allows, or else the colors of its cards."""
        game, chosen = self.game, self.data.get("colors") or ()
        if chosen or not game.colors:
            return [name for name in game.colors if name in chosen]
        leads = [row for row in self.rows if row.part == COMMANDER]
        found = set()
        for row in leads or [row for row in self.rows if row.part == MAIN]:
            its = row.thing.data.get("colors")
            found.update(its if isinstance(its, list) else [])
        return [name for name in game.colors if name in found and (name != game.colorless or len(found) == 1)]

    @cached_property
    def dots(self) -> list[dict]:
        paints = self.game.colors
        return [{"name": name, "paint": paints[name], "ink": text_on(paints[name])} for name in self.colors]

    def _kind(self, row: Row) -> int:
        """Which kind of its game a card is."""
        return self.game.kind_of(str(row.thing.data.get("kind") or ""))

    @property
    def fan(self) -> list:
        """The cards that say most about it: its commander first, and a land last."""

        def telling(row: Row) -> tuple:
            return row.part != COMMANDER, not row.thing.has_picture, self.game.is_last(self._kind(row))

        return [row.thing for row in sorted(self.rows, key=telling)[:FANNED]]

    def _by_kind(self, rows: list[Row]) -> list[dict]:
        """Cards by their kind, each with how many there are, every copy counted. Nothing when they all are the same,
        or none says what it is."""
        names = [*(said(kind["name"]) for kind in self.game.kinds), _("Other cards")]
        found = {}
        for row in rows:
            found.setdefault(self._kind(row), []).append(row)
        if len(found) < 2:
            return []
        return [
            {"name": names[at], "rows": found[at], "total": sum(row.count for row in found[at])}
            for at in self.game.in_order
            if at in found
        ]

    @cached_property
    def kinds(self) -> list[dict]:
        """How many cards of each kind one plays with, the commander among them."""
        return self._by_kind([row for row in self.rows if row.part in (COMMANDER, MAIN)])

    @cached_property
    def groups(self) -> list[dict]:
        """The parts of a deck, and the main one by kind of card, each with how many are in it."""
        found = []
        for part, name in PARTS.items():
            some = [row for row in self.rows if row.part == part]
            whole = {"name": name, "rows": some, "total": self._count(part)}
            found += (self._by_kind(some) if part == MAIN else []) or ([whole] if some else [])
        return found
