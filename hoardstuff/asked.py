"""Reading what a request asks for, the same way on every page."""

from django.contrib import messages
from django.core.paginator import Page, Paginator
from django.utils.http import url_has_allowed_host_and_scheme


def number(text: str | None) -> int:
    """The number of a row as a form sends it. For anything else 0, which no row has."""
    return int(text) if text and text.isdecimal() and len(text) < 19 else 0


def numbers(texts) -> list[int]:
    """The numbers of several rows as a page sends them, each once."""
    return [found for text in dict.fromkeys(texts) if (found := number(text))]


def how_many(text: str | None, most: int) -> int:
    """How many of something a form asks for: at least one."""
    return max(1, min(number(text), most))


PER_PAGE = 120


def page_of(request, rows, most: int = PER_PAGE) -> Page:
    """The rows of the page asked for, or the nearest one there is."""
    return Paginator(rows, most).get_page(request.GET.get("page"))


def kept(request, *without: str) -> str:
    """The rest of the address, for a link that changes only these."""
    left = request.GET.copy()
    for name in without:
        left.pop(name, None)
    return left.urlencode()


def after(request) -> str:
    """Where `next` says to go on to, when that is a page of this site."""
    there = request.GET.get("next", "")
    if not url_has_allowed_host_and_scheme(there, {request.get_host()}, require_https=request.is_secure()):
        return ""
    return there if there.startswith("/") else ""  # anything else would be taken for the name of a page


def refused(request, form) -> None:
    """Says what is wrong with a form that isn't shown again."""
    messages.error(request, " ".join(text for errors in form.errors.values() for text in errors))
