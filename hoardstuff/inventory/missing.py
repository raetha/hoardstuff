"""Where someone goes with a thing that they lack: to add it, or to wish for it."""

from urllib.parse import urlencode

from django.urls import reverse

from hoardstuff import extras


def to_add(shelf, member, within: str = "", by: str = "") -> str:
    """The search for it, with what a source's list says about it filled in. *within* names that list: a set, a run,
    or with *by* the artist or theme."""
    says = {"title": member.title, "maker": member.maker, "year": member.year, "number": member.number}
    says["within"] = within
    if by:
        says["maker"] = says["maker"] or within
    known = {name: says[source] for name, source in shelf.type.has.found_by.items()}
    return f"{reverse('item_find', args=[shelf.pk])}?{_filled(known)}#results"


def to_wish(shelf, member, title: str = "", maker: str = "") -> str:
    """To a wish list of their own, which they can do without adding rights. Nothing while wish lists are off."""
    if not extras.is_on("wish-lists"):
        return ""
    known = {
        "title": title or member.title, "maker": member.maker or maker, "year": member.year, "type": shelf.type.slug,
    }  # fmt: skip
    return f"{reverse('wish_start')}?{_filled(known)}"


def named(shelf, member, within: str) -> str:
    """What to call it on a wish list, where a card or a LEGO set is only clear with its number."""
    match shelf.type.has.numbered:
        case "set and number":
            return f"{member.title} ({within} {member.number})"
        case "number":
            return f"{member.title} ({member.number})"
    return member.title


def _filled(known: dict) -> str:
    return urlencode({name: value for name, value in known.items() if value})
