"""Where someone goes with a thing that they lack: to add it, or to wish for it."""

from urllib.parse import urlencode

from django.urls import reverse

from .models import CollectionType


def to_add(shelf, member) -> str:
    """The search for it, with what a source's list says about it filled in."""
    known = {"title": member.title, "maker": member.maker}
    if shelf.type.lookup == CollectionType.Lookup.SCREEN:
        known["year"] = member.year or ""
    return f"{reverse('item_find', args=[shelf.pk])}?{_filled(known)}#results"


def to_wish(shelf, member, title: str = "") -> str:
    """To a wish list of their own, which they can do without adding rights."""
    known = {"title": title or member.title, "maker": member.maker, "year": member.year, "type": shelf.type.slug}
    return f"{reverse('wish_start')}?{_filled(known)}"


def _filled(known: dict) -> str:
    return urlencode({name: value for name, value in known.items() if value})
