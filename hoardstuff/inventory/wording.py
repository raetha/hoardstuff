"""The words that come with the packages of types, in the language of whoever is looking.

They are kept in the database in English, as anything a person adds to a type is kept in theirs. So they are
translated when they are shown, never before they are stored or compared. The filters work in every template.

Say which type a word is about wherever that is known: a set of LEGO and a set of cards are the same word in English,
and not in every other language."""

from functools import cache
from types import SimpleNamespace

from django import template
from django.utils.translation import get_language, gettext, gettext_noop

from hoardstuff.packages import COLLECTIONS, INCLUDED_VERSIONS, PLUGINS, SUBTYPES, THEMES, Package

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


def _in(packages, language: str) -> dict[str, str]:
    """What the descriptions of these packages say in a language. The first has the last word."""
    found = {}
    for package in packages:
        for catalog in package.catalogs(language):
            found = {word: said for word in package.words if (said := catalog.get(word))} | found
    return found


@cache
def _translated(language: str, kind: str) -> dict[str, str]:
    """What the package of a type and its subtypes say, and for the rest those of others that use the same word. Ours
    come before anyone else's, so that no package changes what another one is called."""
    about = [package for package in COLLECTIONS if package.key == kind]
    about += [package for package in SUBTYPES if kind in (package.key, package.spec["of"])]
    every = [*COLLECTIONS, *SUBTYPES, *THEMES.values(), *PLUGINS.values()]
    return _in([*about, *_ours_first(every)], language)


def _ours_first(packages) -> list[Package]:
    return sorted(packages, key=lambda package: package.key not in INCLUDED_VERSIONS)


@cache
def _of_slug() -> dict[str, Package]:
    return {package.key: package for package in COLLECTIONS}


@cache
def _of_noun() -> dict[str, Package]:
    return {package.spec["noun"]: package for package in reversed(_ours_first(COLLECTIONS))}


def _package(kind) -> Package | None:
    """That of a type. One that someone made is counted as the one that has its noun."""
    return kind.builtin and _of_slug().get(kind.slug) or _of_noun().get(kind.noun)


@register.filter
def said(word, kind=None) -> str:
    """A name, label or choice of a type as people read it. What someone made up themselves stays as it is. *kind* is
    the type it is about, or the name of its package, if that is known."""
    if word not in _words():
        return word or ""
    kind = getattr(kind, "_of_type", kind)  # what a plugin has for it: see plugins/here.py
    slug = kind if isinstance(kind, str) else kind.slug if kind is not None and kind.builtin else ""
    return _translated(get_language() or "en", slug).get(word) or gettext(word)


def of_package(package, word: str, language: str = "") -> str:
    """The same for a text in the description of one package, which needn't be in use, or even here: then *package* is
    what the marketplace says about it."""
    for catalog in package.catalogs(language or get_language() or "en"):
        if found := catalog.get(word):
            return found
    return said(word)


@register.filter
def counted(kind, total: int) -> str:
    """How many things of a type: "3 books"."""
    if package := _package(kind):
        one, many = package.spec["counted"]
        for catalog in package.catalogs(get_language() or "en"):
            if form := catalog.count(one, total):
                break
        else:
            form = one if total == 1 else many
        return form.replace("{n}", str(total))
    return f"{total} {kind.noun}{'' if total == 1 else 's'}"


def one(kind) -> str:
    """One thing of a type with its article, as in "Add an album"."""
    if package := _package(kind):
        return of_package(package, package.spec["one"])
    article = gettext("an %(noun)s") if kind.noun[:1].lower() in "aeiou" else gettext("a %(noun)s")
    return article % {"noun": kind.noun}
