import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Words:
    """What someone knows about a thing. text can be any of it: a title, a name, a publisher."""

    text: str = ""
    title: str = ""
    maker: str = ""
    publisher: str = ""
    year: int | None = None
    number: str = ""  # a set's, or a card's or comic's in its series

    def __str__(self):
        parts = (self.text, self.title, self.maker, self.publisher, self.number, self.year)
        return ", ".join(str(part) for part in parts if part)

    @property
    def as_comic(self) -> str:
        """For lookup.comics.read: "Saga #12"."""
        name = " ".join(part for part in (self.title, self.text) if part)
        return f"{name} #{self.number.lstrip('#')}" if name and self.number else name

    def __bool__(self):
        return bool(str(self))


def plain(text: str) -> list[str]:
    """The words of *text*, without the characters that mean something to a search engine."""
    return re.findall(r"\w+(?:['’.]\w+)*", text)
