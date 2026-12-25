"""The words that come with the built-in types, in the language of whoever is looking.

They are kept in the database in English, as anything a person adds to a type is kept in theirs. So they are
translated when they are shown, never before they are stored or compared. The filters work in every template."""

from functools import cache
from types import SimpleNamespace

from django import template
from django.utils.translation import gettext, gettext_lazy, gettext_noop, ngettext_lazy

from .builtin_types import BUILTIN_TYPES

register = template.Library()

ONE = {
    "book": gettext_lazy("a book"),
    "disc": gettext_lazy("a disc"),
    "album": gettext_lazy("an album"),
    "game": gettext_lazy("a game"),
    "comic": gettext_lazy("a comic"),
    "set": gettext_lazy("a set"),
    "card": gettext_lazy("a card"),
    "sports card": gettext_lazy("a sports card"),
    "coin": gettext_lazy("a coin"),
    "stamp": gettext_lazy("a stamp"),
    "artwork": gettext_lazy("an artwork"),
    "piece of jewelry": gettext_lazy("a piece of jewelry"),
}
COUNTED = {
    "book": ngettext_lazy("%(total)s book", "%(total)s books", "total"),
    "disc": ngettext_lazy("%(total)s disc", "%(total)s discs", "total"),
    "album": ngettext_lazy("%(total)s album", "%(total)s albums", "total"),
    "game": ngettext_lazy("%(total)s game", "%(total)s games", "total"),
    "comic": ngettext_lazy("%(total)s comic", "%(total)s comics", "total"),
    "set": ngettext_lazy("%(total)s set", "%(total)s sets", "total"),
    "card": ngettext_lazy("%(total)s card", "%(total)s cards", "total"),
    "sports card": ngettext_lazy("%(total)s sports card", "%(total)s sports cards", "total"),
    "coin": ngettext_lazy("%(total)s coin", "%(total)s coins", "total"),
    "stamp": ngettext_lazy("%(total)s stamp", "%(total)s stamps", "total"),
    "artwork": ngettext_lazy("%(total)s artwork", "%(total)s artworks", "total"),
    "piece of jewelry": ngettext_lazy("%(total)s piece of jewelry", "%(total)s pieces of jewelry", "total"),
}
SERIES, SET = gettext_noop("Series"), gettext_noop("Set")


@cache
def _words() -> set[str]:
    """Everything that `said` can translate."""
    from . import details

    found = {SERIES, SET}
    for kind in BUILTIN_TYPES:
        found |= {kind["name"], kind["noun"], kind["maker_label"], kind["additions"]}
        for field in kind["fields"]:
            found |= {field["label"], field.get("hint", ""), field.get("unit", ""), *field.get("options", ())}
            if isinstance(field.get("column"), str):
                found.add(field["column"])
    for series in (SERIES, SET):
        kind = SimpleNamespace(maker_label="", series_label=series, signable=True)
        found |= {field.label for field in details.of_every(kind)}
    return found - {""}


@register.filter
def said(word) -> str:
    """A name, label or choice of a type as people read it. What someone made up themselves stays as it is."""
    return gettext(word) if word in _words() else word or ""


@register.filter
def counted(kind, total: int) -> str:
    """How many things of a type: "3 books"."""
    if kind.noun in COUNTED:
        return COUNTED[kind.noun] % {"total": total}
    return f"{total} {kind.noun}{'' if total == 1 else 's'}"


def one(kind) -> str:
    """One thing of a type with its article, as in "Add an album"."""
    if kind.noun in ONE:
        return str(ONE[kind.noun])
    article = gettext("an %(noun)s") if kind.noun[:1].lower() in "aeiou" else gettext("a %(noun)s")
    return article % {"noun": kind.noun}
