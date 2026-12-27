"""What kinds of bundles there are, and what each may say of itself. A row goes by the names of its plugin and its kind,
so neither is ever renamed."""

from collections.abc import Callable
from dataclasses import dataclass, field

MOST_TEXT = 100_000  # letters, for a rule that says no less


@dataclass(frozen=True)
class Words:
    """What people read about a kind that holds things, on the pages of HoardStuff itself. Each can be lazy."""

    one: str  # "Deck"
    many: str  # "Decks"
    inside: str  # "In the deck %(name)s"
    none: str  # "In no deck"
    start: str  # "Start a deck"
    choose: str  # "These go in the deck", before a list of them
    also: str  # "and in the deck", the same after another choice
    put_here: str  # "Put the one here in the deck", about a thing that is in the collection already
    all_in: str  # "Every copy of %(thing)s is in this deck already."
    parts: dict[str, str] = field(default_factory=dict)  # what each part is called


@dataclass(frozen=True)
class Kind:
    plugin: str
    key: str
    # What its data can have: {"text": 300}, or {"words": 50, "each": 300} for a list of texts.
    keeps: dict[str, dict] = field(hash=False)
    parts: tuple[str, ...] = ("",)  # that a thing can be in. The first is where it goes without one
    owned: bool = False  # whether it is of one person, who can change it. Or else of whoever manages the collection
    open: tuple[str, ...] = ()  # what of its data everyone who can add things may change
    holds: bool = False  # whether the things in it are really there, and not in their place
    most: int = 200  # in one collection
    # Goes over the data once more. None when it makes no sense at all.
    check: Callable[[dict], dict | None] = field(default=lambda data: data, hash=False)
    called: Callable = field(default=lambda bundle: bundle.name, hash=False)  # its name for whoever looks
    words: Words | None = field(default=None, hash=False)  # for one that holds things

    def fits(self, shelf) -> bool:
        return self.plugin in shelf.type.plugins and not (self.holds and shelf.public)

    def clean(self, data) -> dict | None:
        """What of this may be kept. It can come from a form, or from a file that someone altered."""
        checked = self.check(self._cut(data))
        return None if checked is None else self._cut(checked)

    def _cut(self, data) -> dict:
        found = {}
        for name, rule in self.keeps.items() if isinstance(data, dict) else ():
            value = data.get(name)
            if "words" in rule and isinstance(value, list):
                value = [word[: rule["each"]] for word in value if isinstance(word, str)][: rule["words"]]
            elif "words" in rule or not isinstance(value, str):
                continue
            else:
                value = value.strip()[: rule.get("text", MOST_TEXT)].strip()
            if value:
                found[name] = value
        return found


NONE = Kind("", "", {})


def every() -> list[Kind]:
    """All that this server knows: what its plugins keep."""
    from hoardstuff.plugins import running  # it needs the tables to be there

    return running.kinds()


def holding() -> list[Kind]:
    return [kind for kind in every() if kind.holds]


def named(plugin: str, key: str) -> Kind | None:
    return next((kind for kind in every() if (kind.plugin, kind.key) == (plugin, key)), None)


def of(bundle) -> Kind:
    """The kind of a bundle, also of one whose plugin isn't there."""
    return named(bundle.plugin, bundle.kind) or NONE
