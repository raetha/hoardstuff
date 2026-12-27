"""One book, laid out for whoever looks: what is in it, and what is missing."""

from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property

from hoardstuff.plugins.features import Bundle, Found, Here, Thing, _, said, today

from .facts import facts_of
from .places import Design, Slot, design_for, design_of
from .printed import Printed, by_key


@dataclass
class Spot:
    """One place, and who has what belongs there."""

    slot: Slot
    state: str  # here, elsewhere, missing, coming, beside or left
    here: list[Found]  # in this collection
    others: list[Found]  # in others that the person can see
    things: list[Thing] = field(default_factory=list)  # the first of those here, or else the others. After show()
    add: str = ""  # where it is added from
    wish: str = ""

    @cached_property
    def title(self) -> str:
        """What the place is called by itself: "1999-P Delaware"."""
        slot = self.slot
        own = slot.title if slot.title and slot.title not in slot.label else ""
        return " ".join(filter(None, (slot.label, own, said(slot.maker) if slot.maker else "")))

    @property
    def thing(self) -> Thing | None:
        return self.things[0] if self.things else None


@dataclass
class Laid:
    name: str
    design: Design
    spots: list[Spot]
    unsure: list = field(default_factory=list)  # what is here and may belong in it, but doesn't say enough
    book: Bundle | None = None  # unless nobody started it yet

    def of(self, *states: str) -> list[Spot]:
        return [spot for spot in self.spots if spot.state in states]

    @cached_property
    def total(self) -> int:
        return sum(not spot.slot.beside for spot in self.of("here", "elsewhere", "missing"))

    @cached_property
    def missing(self) -> int:
        return len(self.of("missing"))

    @property
    def had(self) -> int:
        return self.total - self.missing

    @property
    def percent(self) -> int:
        return self.had * 100 // self.total if self.total else 0

    @property
    def pages(self) -> list[tuple[str, list[Spot]]]:
        """The places with a heading above each group, and the rarities last."""
        found, rare, new = {}, [], []
        for spot in self.spots:
            slot = spot.slot
            if slot.guessed:
                new.append(spot)
                continue
            if slot.beside:
                rare.append(spot)
                continue
            if slot.maker:
                heading = said(slot.maker)
            elif slot.title and slot.year:
                heading = str(slot.year)
            else:
                heading = _("%(year)ss") % {"year": slot.year // 10 * 10} if slot.year else ""
            found.setdefault(heading, []).append(spot)
        if new:
            found[_("Newer than this book")] = new
        return [*found.items(), *([(_("Rare varieties and errors"), rare)] if rare else [])]


def is_for_stamps(here: Here) -> bool:
    return here.shelf.says.get("of") == "stamps"


def name_of(data: dict, name: str) -> str:
    """What a book is called: ours in the language of whoever looks."""
    printed = by_key().get(data.get("printed"))
    return _(printed.name) if printed else name


def _state(here: Here, slot: Slot, inside: list[Found], others: list[Found], left_out: bool) -> str:
    if inside:
        return "here"
    # Someone who only looks at a friend's collection wants to know what the friend lacks.
    if here.shelf.can_add and any(one.mine for one in others):
        return "elsewhere"
    if left_out:
        return "left"
    if slot.beside:
        return "beside"
    return "coming" if slot.year and slot.year > today().year else "missing"


def lay_out(here: Here, books: list[Bundle | Printed]) -> list[Laid]:
    """What is in these books and what is missing, as far as this person may know."""
    alike, laid = here.alike(facts_of), []
    for book in books:
        row = None if isinstance(book, Printed) else book
        design = design_for(row, is_for_stamps(here)) if row else design_of(book)
        placed, unsure = defaultdict(list), []
        for facts, found in alike.items():
            places, perhaps = design.places_of(facts)
            for at in places:
                placed[at] += found
            if perhaps:
                unsure += [one for one in found if one.here]
        left_out, spots = set(row.data.get("left_out", ())) if row else set(), []
        for at, slot in enumerate(design.slots):
            found = placed.get(at, [])
            inside, others = [one for one in found if one.here], [one for one in found if not one.here]
            spots.append(Spot(slot, _state(here, slot, inside, others, slot.key in left_out), inside, others))
        laid.append(Laid(str(row) if row else _(book.name), design, spots, unsure, row))
    return laid


def show(here: Here, laid: Laid) -> None:
    """Gets the things themselves for the page of one book: the first in each place, or the ones elsewhere that could
    fill it, and those that may belong in it."""
    wanted = [(spot, spot.here[:1] or spot.others) for spot in laid.spots]
    things = here.known(one.n for some in (*(some for _spot, some in wanted), laid.unsure) for one in some)
    for spot, some in wanted:
        spot.things = [things[one.n] for one in some if one.n in things]
    unsure = [things[one.n] for one in laid.unsure if one.n in things]
    laid.unsure = sorted(unsure, key=lambda thing: (thing.title.casefold(), thing.n))


def new_from(here: Here, laid: Laid, slot: Slot) -> dict:
    """What is known of a coin or stamp that isn't there yet, for the form where it is added."""
    design = laid.design
    if slot.title and slot.title != slot.face_value:
        title = f"{design.coin}: {slot.title}" if design.printed and design.coin else slot.title
    else:
        title = design.coin or " ".join(filter(None, (slot.face_value, slot.maker))) or laid.name
    if is_for_stamps(here) and not slot.title:
        title = f"{laid.name} {slot.number}".strip()
    data = {
        "face_value": slot.face_value or design.face_value,
        "mint_mark": slot.mint or ("P" if slot.marked else ""),
        "variety": slot.variety,
        "catalogue_number": slot.number,
    }
    return {"title": title, "maker": slot.maker or design.maker, "year": slot.year, "data": data}
