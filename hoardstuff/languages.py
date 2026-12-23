"""Which languages there are, and which one someone sees.

A folder in locale/ with a compiled translation is a language that people can pick. Nothing else lists them."""

from pathlib import Path

from django.conf import settings
from django.conf.locale import LANG_INFO
from django.contrib.auth.decorators import login_not_required
from django.http import Http404
from django.utils import translation
from django.views.decorators.cache import cache_control

OURS = "en"  # what the text in the code is written in


def _name(code: str) -> str:
    """What a language calls itself."""
    name = LANG_INFO.get(code, {}).get("name_local", code)
    return name[:1].upper() + name[1:]


def found(folder: Path) -> list[tuple[str, str]]:
    """The languages with a translation in *folder*, and English. For settings.LANGUAGES."""
    codes = {translation.to_language(path.parts[-3]) for path in folder.glob("*/LC_MESSAGES/django.mo")}
    return sorted(((code, _name(code)) for code in codes | {OURS}), key=lambda language: language[1].casefold())


def _known(code: str) -> str:
    """The code itself if there is such a language here. One can be gone, or misspelt in the container."""
    return code if code in dict(settings.LANGUAGES) else ""


def default() -> str:
    """The server's language, for whoever hasn't picked one and for pages without an account."""
    from hoardstuff import siteconfig

    return _known(siteconfig.get("language")) or OURS


def of(person) -> str:
    """The language to show or write to someone in. *person* can be nobody."""
    if len(settings.LANGUAGES) == 1:
        return OURS
    return _known(getattr(person, "language", "")) or default()


@login_not_required
@cache_control(public=True, max_age=3600)
def words(request, language):
    """What the scripts say, in one language."""
    from django.views.i18n import JavaScriptCatalog

    if not _known(language):
        raise Http404
    with translation.override(language):
        return JavaScriptCatalog.as_view()(request)


class LanguageMiddleware:
    """Shows each page in the language of whoever asks for it."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        language = of(request.user)
        with translation.override(language):
            response = self.get_response(request)
        response.headers.setdefault("Content-Language", language)
        return response
