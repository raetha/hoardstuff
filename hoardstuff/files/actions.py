"""What someone can do with the files of a thing, such as receipts."""

from django.shortcuts import get_object_or_404
from django.utils.translation import gettext as _

from hoardstuff.actions import Did, Refused
from hoardstuff.inventory import history
from hoardstuff.inventory.access import open_to_change
from hoardstuff.inventory.models import HERE, Action, Collection
from hoardstuff.plugins.files import BadFile

from . import keeping
from .models import Attachment

RECENT = 20


def recent(person, item) -> list[Attachment]:
    """Files this person added to other things, since one receipt often is for several."""
    mine = Attachment.objects.filter(file__added_by=person).exclude(file__in=item.attachments.values("file"))
    if not mine.exists():
        return []
    shelves = list(Collection.objects.visible_to(person).order_by().values_list("pk", flat=True))
    found = {}
    mine = mine.filter(item__collection__in=shelves, **{f"item__{name}": value for name, value in HERE.items()})
    for one in mine.select_related("item__box").order_by("-pk")[: RECENT * 5]:
        found.setdefault(one.file_id, one)
    return list(found.values())[:RECENT]


def _put(person, pk: int, work) -> Did:
    thing = open_to_change(person, pk)
    try:
        with history.doing(person, Action.Kind.FILES, thing) as done:
            history.watch_rows("files", thing)
            one = work(thing)
    except BadFile as exc:
        raise Refused(str(exc)) from None
    return Did(done, _("File added."), thing, one)


def add(person, pk: int, upload, *, what: str = "", shared: bool = False) -> Did:
    """Gives a thing a file that someone sent. What it has then is beside it."""
    return _put(person, pk, lambda thing: keeping.add(thing, upload, by=person, what=_what(what), shared=shared))


def add_earlier(person, pk: int, earlier: int, *, what: str = "", shared: bool = False) -> Did:
    """Gives it one that this person added to another thing, by the number that it has there."""

    def work(thing):
        one = next((one for one in recent(person, thing) if one.pk == earlier), None)
        if one is None:
            raise BadFile(_("Choose a file."))
        return keeping.put(thing, one.file, title=one.title, what=_what(what), shared=shared)

    return _put(person, pk, work)


def _what(said: str) -> str:
    return said if said in Attachment.What.values else Attachment.What.OTHER


def remove(person, pk: int, file: int) -> Did:
    thing = open_to_change(person, pk)
    one = get_object_or_404(thing.attachments, pk=file)
    with history.doing(person, Action.Kind.FILES, thing) as done:
        history.watch_rows("files", thing)
        keeping.drop(one)
    return Did(done, _("File removed."), thing)


def share(person, pk: int, file: int, shared: bool) -> Did:
    """Says whether everyone who sees the thing sees its file, or only those who know what it cost."""
    thing = open_to_change(person, pk)
    one = get_object_or_404(thing.attachments, pk=file)
    with history.doing(person, Action.Kind.FILES, thing) as done:
        history.watch_rows("files", thing)
        one.shared = shared
        one.save(update_fields=["shared"])
    return Did(done, _("Saved."), thing, one)
