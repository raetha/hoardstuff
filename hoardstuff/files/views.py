from django.contrib import messages
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404
from django.shortcuts import redirect
from django.utils.csp import CSP
from django.views.decorators.csp import csp_override
from django.views.decorators.http import require_POST

from hoardstuff.actions import Refused
from hoardstuff.asked import number
from hoardstuff.inventory import history
from hoardstuff.inventory.access import open_item

from . import actions, keeping
from .models import Attachment
from .reading import ACCEPT, KINDS


def shown(user, item, *, can_edit: bool) -> dict:
    """What a thing's own page needs. Public pages and lists never get it."""
    found = keeping.seen_by(user, item)
    if not can_edit:
        return {"files": found}
    return {
        "files": found, "files_what": Attachment.What.choices, "files_accept": ACCEPT, "files_change": True,
        "files_add": bool(keeping.room()) and len(found) < keeping.MOST,
        "files_recent": actions.recent(user, item), "files_others": bool(item.collection.roles),
    }  # fmt: skip


@require_POST
def add(request, pk):
    said = {"what": request.POST.get("what", ""), "shared": "shared" in request.POST}
    try:
        if upload := request.FILES.get("file"):
            did = actions.add(request.user, pk, upload, **said)
        else:
            did = actions.add_earlier(request.user, pk, number(request.POST.get("earlier", "")), **said)
    except Refused as no:
        messages.error(request, no.says)
    else:
        history.tell(request, did.says, did.done)
    return redirect("item", pk)


@require_POST
def change(request, pk, file):
    """Takes a file away, or says who sees it."""
    if "remove" in request.POST:
        did = actions.remove(request.user, pk, file)
    else:
        did = actions.share(request.user, pk, file, request.POST.get("shared") == "1")
    history.tell(request, did.says, did.done)
    return redirect("item", pk)


# Nothing in a file may load or run anything here. A PDF is drawn by the browser's own viewer.
@csp_override({"default-src": [CSP.NONE], "frame-ancestors": [CSP.NONE]})
def open_file(request, pk, file, kind):
    return answer(request.user, open_item(request.user, pk), file, kind)


def answer(person, thing, file: int, kind: str = "") -> FileResponse:
    """What is in a file of a thing, for someone who sees that thing."""
    one = next((one for one in keeping.seen_by(person, thing) if one.pk == file), None)
    if one is None or (kind and one.file.kind != kind):
        raise Http404
    try:
        content = default_storage.open(keeping.path(one.file.name))
    except FileNotFoundError as exc:
        raise Http404 from exc
    known = KINDS[one.file.kind]
    # Not kept by the browser: who may see it can change, and others may use the same computer.
    return FileResponse(
        content, content_type=known.mime, as_attachment=not known.opens, filename=one.title,
        headers={"Cache-Control": "private, no-store"},
    )  # fmt: skip
