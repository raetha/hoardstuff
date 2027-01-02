"""What plugins and services say, in the language of whoever reads it.

Each brings its own translations (packages/po.py). A text is looked for in those first, and then in HoardStuff's, which
have what every form and page says, such as "Save". So one plugin never changes what another or HoardStuff itself says,
even if both use the same word for different things.

In its code that works by what it imports: plugins/features.py and plugins/__init__.py hand out marks such as `_` that
belong to the package being loaded. In its templates, the tags of Django ask whatever is active, so `Words.first` puts
the package's words there while one is filled in."""

from contextlib import contextmanager
from contextvars import ContextVar

from django.conf import settings
from django.utils import translation
from django.utils.functional import lazy
from django.utils.translation import trans_real

BETWEEN = "\x04"  # a context and its text, as gettext has them
_package = ContextVar("package", default=None)  # that is being loaded


@contextmanager
def loading(package):
    """What is imported meanwhile belongs to this package. None is for what has no translations of its own."""
    before = _package.set(package)
    try:
        yield
    finally:
        _package.reset(before)


class Words:
    """The marks for translation of one package."""

    def __init__(self, package=None):
        self._package = package

    def _catalogs(self, language: str | None = None):
        return self._package.catalogs(language or translation.get_language() or "en") if self._package else ()

    def find(self, text: str, context: str = "", language: str | None = None) -> str:
        """What the package has for a text, or nothing."""
        return next(filter(None, (one.get(text, context) for one in self._catalogs(language))), "")

    def find_count(self, one: str, number: int, context: str = "", language: str | None = None) -> str:
        return next(filter(None, (each.count(one, number, context) for each in self._catalogs(language))), "")

    def gettext(self, text: str) -> str:
        return self.find(text) or translation.gettext(text)

    def ngettext(self, one: str, many: str, number: int) -> str:
        return self.find_count(one, number) or translation.ngettext(one, many, number)

    def pgettext(self, context: str, text: str) -> str:
        return self.find(text, context) or translation.pgettext(context, text)

    @contextmanager
    def first(self):
        """Looks here first in all that is translated meanwhile, as in a template."""
        with _active(_Mixed(self, _now()) if self._package and self._package.locale else None):
            yield


class _Mixed:
    """Stands where Django keeps the translation that is active, and passes on what the package doesn't have."""

    def __init__(self, words: Words, base):
        self.words, self.base = words, base
        self.language = base.to_language()

    def gettext(self, text: str) -> str:
        context, _between, plain = text.rpartition(BETWEEN)
        return self.words.find(plain, context, self.language) or self.base.gettext(text)

    def ngettext(self, one: str, many: str, number: int) -> str:
        context, _between, plain = one.rpartition(BETWEEN)
        return self.words.find_count(plain, number, context, self.language) or self.base.ngettext(one, many, number)

    def to_language(self) -> str:
        return self.language


def _now():
    return getattr(trans_real._active, "value", None) or trans_real.translation(settings.LANGUAGE_CODE)


@contextmanager
def _active(instead):
    """Django only takes the name of a language here, so this goes around it. None leaves what is there."""
    there, before = hasattr(trans_real._active, "value"), getattr(trans_real._active, "value", None)
    if instead is None:
        yield
        return
    trans_real._active.value = instead
    try:
        yield
    finally:
        if there:
            trans_real._active.value = before
        else:
            del trans_real._active.value


@contextmanager
def ours():
    """HoardStuff's own words again, for what it adds in the middle of a plugin's template."""
    now = getattr(trans_real._active, "value", None)
    with _active(now.base if isinstance(now, _Mixed) else None):
        yield


MARKS = ("_", "gettext", "gettext_lazy", "ngettext", "pgettext", "pgettext_lazy")


def mark(name: str):
    """One of those, for the package that is being loaded."""
    words = Words(_package.get())
    plain = name.removesuffix("_lazy")
    found = words.gettext if plain == "_" else getattr(words, plain)
    return lazy(found, str) if name.endswith("_lazy") else found
