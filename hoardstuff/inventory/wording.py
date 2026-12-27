"""The words that come with the packages of types, in the language of whoever is looking.

They are kept in the database in English, as anything a person adds to a type is kept in theirs. So they are
translated when they are shown, never before they are stored or compared. The filters work in every template."""

from functools import cache
from gettext import c2py
from types import SimpleNamespace

from django import template
from django.utils.translation import get_language, gettext, gettext_noop

from hoardstuff.packages import COLLECTIONS, PLUGINS, SUBTYPES, THEMES

register = template.Library()

SERIES, SET = gettext_noop("Series"), gettext_noop("Set")


@cache
def _words() -> set[str]:
    """Everything that `said` can translate."""
    from . import details

    found = {SERIES, SET}
    for package in (*COLLECTIONS, *SUBTYPES, *THEMES.values(), *PLUGINS.values()):
        found |= package.words
    for series in (SERIES, SET):
        kind = SimpleNamespace(maker_label="", series_label=series, signable=True)
        found |= {field.label for field in details.of_every(kind)}
    return found - {""}


@cache
def _translated(language: str) -> dict[str, str]:
    """What the packages themselves have in a language. Two that use one word can share its translation."""
    found = {}
    for package in (*COLLECTIONS, *SUBTYPES, *THEMES.values(), *PLUGINS.values()):
        found = package.locale.get(language, {}).get("words", {}) | found
    return found


@cache
def _of_noun() -> dict[str, object]:
    return {package.spec["noun"]: package for package in COLLECTIONS}


@register.filter
def said(word) -> str:
    """A name, label or choice of a type as people read it. What someone made up themselves stays as it is."""
    if word not in _words():
        return word or ""
    return _translated(get_language() or "en").get(word) or gettext(word)


@register.filter
def counted(kind, total: int) -> str:
    """How many things of a type: "3 books"."""
    if package := _of_noun().get(kind.noun):
        there = package.locale.get(get_language() or "en", {})
        if "counted" in there:
            form = there["counted"][c2py(there["plural"].partition("plural=")[2].rstrip(";"))(total)]
        else:
            form = package.spec["counted"][total != 1]
        return form.replace("{n}", str(total))
    return f"{total} {kind.noun}{'' if total == 1 else 's'}"


def one(kind) -> str:
    """One thing of a type with its article, as in "Add an album"."""
    if package := _of_noun().get(kind.noun):
        return said(package.spec["one"])
    article = gettext("an %(noun)s") if kind.noun[:1].lower() in "aeiou" else gettext("a %(noun)s")
    return article % {"noun": kind.noun}
