"""What someone can say about a series in a collection, or about one artist or theme: ask the sources what is in it,
and what shouldn't count as missing."""

from django.db import transaction
from django.http import Http404
from django.utils.translation import gettext as _

from hoardstuff import lookup
from hoardstuff.actions import Did, Refused

from . import series
from .access import open_collection
from .models import ADDS, Collection
from .wording import said


def label(shelf, by: str) -> str:
    """What it is called: a series, a set, a theme or an artist."""
    return (
        (said(shelf.type.has.by_maker, shelf.type) or _("Made by")) if by else said(shelf.type.series_label, shelf.type)
    )


def _open(person, pk: int, key: str, by: str):
    shelf = open_collection(person, pk, *ADDS)
    first = series.things_of(shelf, key, by).first()
    if first is None:
        raise Http404
    return shelf, first


def look_up(person, pk: int, key: str, by: str = "") -> Did:
    shelf, _first = _open(person, pk, key, by)
    try:
        row = series.look_up(shelf, key, by)
    except lookup.SourceError as exc:
        raise Refused(str(exc)) from None
    if not (row and row.source):
        raise Refused(_("No source lists this %(label)s.") % {"label": label(shelf, by).lower()})
    return Did(None, _("This is what %(source_name)s lists.") % {"source_name": lookup.source_name(row.source)}, shelf)


@transaction.atomic
def count(
    person, pk: int, key: str, by: str = "", *, off: bool | None = None, leave: str = "", again: str = ""
) -> Did:  # fmt: skip
    """Says what should count as missing: nothing (*off*), all but one (*leave*), or one after all (*again*)."""
    shelf, first = _open(person, pk, key, by)
    Collection.objects.select_for_update().get(pk=pk)  # so that two people leaving things out don't undo each other
    name = first.maker[:200] if by else first.series
    row, _made = shelf.series.get_or_create(series_key=key, by=by, defaults={"name": name})
    if off is not None:
        row.off = off
    elif leave:
        layout = series.lay_out(person, shelf, [key], by=by)[key]
        known = {member.key for spot in layout.spots if (member := spot.member)}
        row.left_out = sorted({*row.left_out, leave} & known)
    elif again:
        row.left_out = [kept for kept in row.left_out if kept != again]
    row.save()
    return Did(None, _("Saved."), shelf)
