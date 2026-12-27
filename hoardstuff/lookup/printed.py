"""What the sources of cards say for the list that cards are recognized by. The plugin Card scanning reads it."""

from dataclasses import astuple, dataclass


@dataclass(frozen=True)
class Printed:
    """What is printed on a card, as far as its source says. Empty for what it doesn't."""

    name: str = ""  # with the other one it has on this printing, if any, after a |
    set_code: str = ""
    number: str = ""
    year: str = ""
    picture: str = ""  # the start of its address, where that can't be told from the card's number at the source

    def pack(self) -> str:
        return "\t".join(" ".join(one.split()) for one in astuple(self)).rstrip("\t")

    @classmethod
    def unpack(cls, text: str) -> Printed:
        return cls(*text.split("\t")[:5])


@dataclass(frozen=True)
class Listed:
    """One side of a card, as its source lists it for scripts/card_pictures.py."""

    source_id: str
    picture: str  # the address of a small one
    printed: Printed
