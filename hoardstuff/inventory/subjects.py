"""What things are about: everything that matches a keyword, a theme or a series, in every collection and of every type.

Which details say what a thing is about comes from the package of its type: a field marked `subject`, such as a genre,
and the feature `maker_is_subject`, such as for the theme of a LEGO set. In a type that someone made, and among the
fields someone added, it is every list. A series always is one, and so are the keywords recognized in pictures.

A detail that says it goes before a title that happens to have the name in it."""

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from urllib.parse import urlencode

from django.urls import reverse
from django.utils.translation import gettext as _

from . import series as whole_series
from . import things as all_things
from .models import _without_article
from .wording import said

LONGEST = 300  # letters of a name or title that are looked at
SHORTEST = 3  # letters of a name that is looked for inside longer ones
LISTS = 6  # collections of one type to link to for what is missing
TITLE, WITHIN, SAME = 1, 2, 3  # how well a thing matches
# The year a comic began tells two runs apart, and says nothing about what they are about.
BEGAN = re.compile(r" ?\(\d{4}[^()]*\)$")


@lru_cache(maxsize=65536)  # thousands of things share a few names
def plain(text: str) -> str:
    """Its words, the same for every way of writing them: "The Spider-Man" and "Spider Man" are one."""
    text = BEGAN.sub("", " ".join(text[:LONGEST].split()))
    letters = unicodedata.normalize("NFKD", _without_article(text).casefold())
    spaced = ("" if unicodedata.combining(one) or one in "'’" else one if one.isalnum() else " " for one in letters)
    return " ".join("".join(spaced).split()) or text.casefold()


def name_of(text: str) -> str:
    """What to look for when someone follows this detail."""
    return BEGAN.sub("", " ".join(text[:LONGEST].split())) or text


def href(text: str) -> str:
    """Everything that matches this."""
    return f"{reverse('matching')}?{urlencode({'name': name_of(text)})}"


def is_subject(kind) -> bool:
    """Whether who made one of these isn't a person or company but what it is about: a theme of LEGO, or a game."""
    return kind.has.maker_is_subject


def fields_of(shelf) -> dict[str, str]:
    """The fields of a collection that say what its things are about, with the name of each, in English."""
    return {
        spec["key"]: spec["label"]
        for spec in shelf.fields
        if spec.get("subject")
        or spec["kind"] == "list"
        and not spec.get("spans")
        and (not shelf.type.builtin or spec["key"].startswith("my-"))
    }


@dataclass(frozen=True)
class Match:
    how: int
    label: str = ""  # of the detail that says so, translated. Empty for a title
    value: str = ""
    path: str = ""

    @property
    def says(self) -> str:
        """Why a thing is among what was found."""
        if self.how == TITLE:
            return _("In its title")
        label = _("In its pictures") if self.path == "seen" else self.label
        return _("%(label)s: %(value)s") % {"label": label, "value": self.value}


class Finder:
    """Tells which things are about one name."""

    def __init__(self, name: str):
        self.name = name_of(name.strip())
        self.plain = plain(name)
        self._known: dict[str, int] = {}  # a value of a detail, and how well it matches
        self._fields: dict[int, list[tuple[str, str]]] = {}  # of a collection
        # Most titles lack the longest word, which is quicker to see than to compare them.
        self._longest = max(self.plain.split(), key=len, default="")

    def _value(self, text: str) -> int:
        known = self._known.get(text)
        if known is None:
            words = plain(text)
            inside = len(self.plain) >= SHORTEST and f" {self.plain} " in f" {words} "
            known = self._known[text] = SAME if words == self.plain else WITHIN if inside else 0
        return known

    def _title(self, title: str) -> bool:
        """A single word, such as City or Alien, is in many titles that have nothing to do with it, so a title has to
        begin with it."""
        if title.isascii() and "'" not in title and self._longest not in title.lower():
            return False
        words = plain(title)
        if words == self.plain:
            return True
        if len(self.plain) < SHORTEST:
            return False
        return words.startswith(f"{self.plain} ") or " " in self.plain and f" {self.plain} " in f" {words} "

    def match(self, thing) -> Match | None:
        """How well a thing is about this, by the detail that says it best."""
        shelf, best = thing.collection, None
        if (fields := self._fields.get(shelf.pk)) is None:
            fields = self._fields[shelf.pk] = list(fields_of(shelf).items())
        told = [(thing.series, "series", shelf.type.series_label)] if thing.series else []
        if thing.maker and is_subject(shelf.type):
            told.insert(0, (thing.maker, "maker", shelf.type.maker_label))
        for key, label in fields:
            if value := thing.data.get(key):
                told += [(str(one), f"data.{key}", label) for one in (value if isinstance(value, list) else [value])]
        for value, path, label in told:
            how = self._value(value)
            if how and (best is None or how > best.how):
                best = Match(how, said(label, shelf.type), said(value, shelf.type), path)
                if how == SAME:
                    return best
        if best is None:
            # A computer guessed these, so what people or a source said goes first.
            seen = next((word for word in thing.seen if self._value(word)), None)
            if seen:
                return Match(WITHIN, "", seen, "seen")
        return best or (Match(TITLE) if self._title(thing.title) else None)


@dataclass
class Group:
    """What there is of one type, the best matches first."""

    kind: object  # the CollectionType
    things: list = field(default_factory=list)
    matches: dict[int, Match] = field(default_factory=dict)  # by the number of each thing

    @property
    def total(self) -> int:
        return len(self.things)

    @property
    def told(self) -> bool:
        """Whether a detail of any says so, and not only a title."""
        return any(match.how > TITLE for match in self.matches.values())

    def lists(self) -> list[tuple[object, str]]:
        """The collections with a series or theme of exactly this name, each with its page, which says what is
        missing."""
        found = {}
        for thing in self.things:
            match, shelf = self.matches[thing.pk], thing.collection
            if match.how != SAME or match.path not in ("series", "maker") or shelf.type.series_label == "Set":
                continue
            by = "maker" if match.path == "maker" else ""
            if by and not shelf.type.has.by_maker:
                continue
            asked = {"by": by, "series": whole_series.key_of(thing, by)}
            address = urlencode({name: value for name, value in asked.items() if value})
            found.setdefault((shelf.pk, address), (shelf, f"{reverse('series', args=[shelf.pk])}?{address}"))
        return list(found.values())[:LISTS]


def groups(user, name: str) -> list[Group]:
    """Everything this person sees that matches a name, by type. Types where only titles have it come last."""
    finder, found = Finder(name), {}
    for thing in all_things.seen_by(user).things:
        if match := finder.match(thing):
            kind = thing.collection.type
            group = found.setdefault(kind.pk, Group(kind))
            group.things.append(thing)
            group.matches[thing.pk] = match
    for group in found.values():
        group.things.sort(key=lambda thing: -group.matches[thing.pk].how)  # by title within each
    return sorted(found.values(), key=lambda group: (not group.told, said(group.kind.name, group.kind).casefold()))
