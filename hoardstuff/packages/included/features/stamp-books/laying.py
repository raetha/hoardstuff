"""One book, laid out for whoever looks: what is in it, and what is missing."""

from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property

from hoardstuff.plugins.features import Bundle, Found, Here, Thing, _, today

from .facts import facts_of
from .places import Design, Slot, design_for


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

    @property
    def title(self) -> str:
        return self.slot.label

    @property
    def thing(self) -> Thing | None:
        return self.things[0] if self.things else None


@dataclass
class Laid:
    book: Bundle
    design: Design
    spots: list[Spot]
    unsure: list = field(default_factory=list)  # what is here and may belong in it, but doesn't say enough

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
        """The places, with the year above those that go by one, and the rarities last."""
        found, rare = {}, []
        for spot in self.spots:
            group = rare if spot.slot.beside else found.setdefault(str(spot.slot.year or ""), [])
            group.append(spot)
        return [*found.items(), *([(_("Rare varieties and errors"), rare)] if rare else [])]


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


def lay_out(here: Here, books: list[Bundle]) -> list[Laid]:
    """What is in these books and what is missing, as far as this person may know."""
    alike, laid = here.alike(facts_of), []
    for book in books:
        design, placed, unsure = design_for(book), defaultdict(list), []
        for facts, found in alike.items():
            places, perhaps = design.places_of(facts)
            for at in places:
                placed[at] += found
            if perhaps:
                unsure += [one for one in found if one.here]
        left_out, spots = set(book.data.get("left_out", ())), []
        for at, slot in enumerate(design.slots):
            found = placed.get(at, [])
            inside, others = [one for one in found if one.here], [one for one in found if not one.here]
            spots.append(Spot(slot, _state(here, slot, inside, others, slot.key in left_out), inside, others))
        laid.append(Laid(book, design, spots, unsure))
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


def new_from(laid: Laid, slot: Slot) -> dict:
    """What is known of a stamp that isn't there yet, for the form where it is added."""
    data = {"face_value": laid.design.face_value, "catalogue_number": slot.number}
    title = slot.title or f"{laid.book.name} {slot.number}"
    return {"title": title, "maker": laid.design.maker, "year": slot.year, "data": data}
