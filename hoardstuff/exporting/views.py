from django.contrib import messages
from django.http import Http404, HttpResponse, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.utils.text import slugify

from hoardstuff.inventory.views import _collections, _open

from .formats import FORMATS, zipped
from .gather import Export


def export(request, pk=None):
    """Choosing what to take, and how. From a collection's page, that collection."""
    one = _open(request.user, pk) if pk else None
    shelves = [one] if one else list(_collections(request.user))
    for shelf in shelves:
        shelf.role = shelf.role_of(request.user)
    return render(request, "export.html", {"one": one, "shelves": shelves, "formats": FORMATS})


def export_file(request):
    asked = {int(pk) for pk in request.GET.getlist("collection") if pk.isdecimal()}
    if not asked:
        messages.error(request, "Choose at least one collection.")
        return redirect("export")
    shelves = list(_collections(request.user).filter(pk__in=asked))
    form = FORMATS.get(request.GET.get("format", ""))
    if len(shelves) != len(asked) or not form:
        raise Http404
    made = Export(request.user, shelves, pictures="pictures" in request.GET)
    what = (slugify(shelves[0].name) or "collection") if len(shelves) == 1 else "collections"
    name = f"hoardstuff-{what}-{timezone.localdate():%Y-%m-%d}"
    written = form.write(made, name)
    if made.pictures or len(written) > 1:
        response = StreamingHttpResponse(zipped(written, made.files), content_type="application/zip")
        file = f"{name}.zip"
    else:
        [(file, content)] = written
        response = HttpResponse(content, content_type=form.mime)
    response["Content-Disposition"] = content_disposition_header(True, file)
    response["Cache-Control"] = "private, no-store"
    return response
