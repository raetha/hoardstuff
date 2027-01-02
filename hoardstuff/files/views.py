from django.contrib import messages
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils.csp import CSP
from django.utils.translation import gettext as _
from django.views.decorators.csp import csp_override
from django.views.decorators.http import require_POST

from hoardstuff.inventory import history
from hoardstuff.inventory.access import open_item, open_to_change
from hoardstuff.inventory.models import HERE, Action, Collection
from hoardstuff.plugins.files import BadFile

from . import keeping
from .models import Attachment
from .reading import ACCEPT, KINDS

RECENT = 20


def shown(user, item, *, can_edit: bool) -> dict:
    """What a thing's own page needs. Public pages and lists never get it."""
    found = keeping.seen_by(user, item)
    if not can_edit:
        return {"files": found}
    return {
        "files": found, "files_what": Attachment.What.choices, "files_accept": ACCEPT, "files_change": True,
        "files_add": bool(keeping.room()) and len(found) < keeping.MOST,
        "files_recent": _recent(user, item), "files_others": bool(item.collection.roles),
    }  # fmt: skip


def _recent(user, item) -> list[Attachment]:
    """Files this person added to other things, since one receipt often is for several."""
    mine = Attachment.objects.filter(file__added_by=user).exclude(file__in=item.attachments.values("file"))
    if not mine.exists():
        return []
    shelves = list(Collection.objects.visible_to(user).order_by().values_list("pk", flat=True))
    found = {}
    mine = mine.filter(item__collection__in=shelves, **{f"item__{name}": value for name, value in HERE.items()})
    for one in mine.select_related("item__box").order_by("-pk")[: RECENT * 5]:
        found.setdefault(one.file_id, one)
    return list(found.values())[:RECENT]


@require_POST
def add(request, pk):
    thing = open_to_change(request.user, pk)
    what = request.POST.get("what", "")
    what = what if what in Attachment.What.values else Attachment.What.OTHER
    said = {"what": what, "shared": "shared" in request.POST}
    earlier = request.POST.get("earlier", "")
    try:
        with history.doing(request.user, Action.Kind.FILES, thing) as done:
            history.watch_rows("files", thing)
            if upload := request.FILES.get("file"):
                keeping.add(thing, upload, by=request.user, **said)
            elif one := next((one for one in _recent(request.user, thing) if str(one.pk) == earlier), None):
                keeping.put(thing, one.file, title=one.title, **said)
            else:
                raise BadFile(_("Choose a file."))
    except BadFile as exc:
        messages.error(request, str(exc))
    else:
        history.tell(request, _("File added."), done)
    return redirect("item", pk)


@require_POST
def change(request, pk, file):
    """Takes a file away, or says who sees it."""
    thing = open_to_change(request.user, pk)
    one = get_object_or_404(thing.attachments, pk=file)
    with history.doing(request.user, Action.Kind.FILES, thing) as done:
        history.watch_rows("files", thing)
        if "remove" in request.POST:
            keeping.drop(one)
        else:
            one.shared = request.POST.get("shared") == "1"
            one.save(update_fields=["shared"])
    history.tell(request, _("File removed.") if "remove" in request.POST else _("Saved."), done)
    return redirect("item", pk)


# Nothing in a file may load or run anything here. A PDF is drawn by the browser's own viewer.
@csp_override({"default-src": [CSP.NONE], "frame-ancestors": [CSP.NONE]})
def open_file(request, pk, file, kind):
    thing = open_item(request.user, pk)
    one = next((one for one in keeping.seen_by(request.user, thing) if one.pk == file), None)
    if one is None or one.file.kind != kind:
        raise Http404
    try:
        content = default_storage.open(keeping.path(one.file.name))
    except FileNotFoundError as exc:
        raise Http404 from exc
    known = KINDS[kind]
    # Not kept by the browser: who may see it can change, and others may use the same computer.
    return FileResponse(
        content, content_type=known.mime, as_attachment=not known.opens, filename=one.title,
        headers={"Cache-Control": "private, no-store"},
    )  # fmt: skip
