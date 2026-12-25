from django.contrib import messages
from django.db.models import Count
from django.http import Http404, HttpResponse, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone, translation
from django.utils.http import content_disposition_header
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff import languages
from hoardstuff.asked import numbers
from hoardstuff.inventory import private
from hoardstuff.inventory.access import collections_of, open_collection
from hoardstuff.inventory.models import CHANGES_ALL, Item

from .formats import FORMATS, zipped
from .gather import Export


def export(request, pk=None, mine=False):
    """Choosing what to take, and how: one collection, several, or only someone's own things from all of them."""
    one = open_collection(request.user, pk) if pk else None
    shelves = [one] if one else list(collections_of(request.user))
    own = Item.objects.filter(private.belonging_to(request.user), collection__in=shelves).order_by()
    counts = dict(own.values_list("collection").annotate(Count("pk")))
    for shelf in shelves:
        shelf.role = shelf.role_of(request.user)
        shelf.yours = counts.get(shelf.pk, 0)
    if mine:
        shelves = [shelf for shelf in shelves if shelf.yours]
    context = {
        "one": one, "mine": mine, "shelves": shelves, "formats": FORMATS,
        "some_yours": one and 0 < one.yours < one.items.count(),
        "let_go": Item.everything.filter(collection__in=shelves, binned_at=None).filter(
            private.known_to(request.user, shelves)).exclude(gone="").exists(),
        "partly": any(shelf.role not in CHANGES_ALL for shelf in shelves),
    }  # fmt: skip
    return render(request, "export.html", context)


@require_POST  # it takes a while to make, so nothing should ask for it by following links
def export_everything(request):
    """All that someone can see, in the one form that can be brought back."""
    name = f"hoardstuff-everything-{timezone.localdate():%Y-%m-%d}"
    with translation.override(languages.OURS):
        shelves = list(collections_of(request.user))
        made = Export(request.user, shelves, pictures=True, papers=True, let_go=True, whole=True)
        written = FORMATS["json"].write(made, name)
    response = StreamingHttpResponse(zipped(written, made.files), content_type="application/zip")
    return _sent(response, f"{name}.zip")


def _sent(response, file: str):
    response["Content-Disposition"] = content_disposition_header(True, file)
    response["Cache-Control"] = "private, no-store"
    return response


def export_file(request):
    mine = "mine" in request.GET
    back = "export_mine" if mine else "export"
    asked = set(numbers(request.GET.getlist("collection")))
    if not asked:
        messages.error(request, _("Choose at least one collection."))
        return redirect(back)
    shelves = list(collections_of(request.user).filter(pk__in=asked))
    form = FORMATS.get(request.GET.get("format", ""))
    if len(shelves) != len(asked) or not form:
        raise Http404
    wanted = {name: name in request.GET for name in ("pictures", "papers", "let_go")}
    what = (slugify(shelves[0].name) or "collection") if len(shelves) == 1 else "collections"
    what = f"my-things-{what}" if mine and len(shelves) == 1 else "my-things" if mine else what
    name = f"hoardstuff-{what}-{timezone.localdate():%Y-%m-%d}"
    with translation.override(languages.OURS):  # so that every export reads the same, here and elsewhere
        made = Export(request.user, shelves, **wanted, mine=mine)
        written = form.write(made, name) if made.document["collections"] else []
    if not written:
        messages.error(
            request,
            _("There are no books in that.")
            if shelves and form is FORMATS["goodreads"]
            else _("Nothing in there is yours."),
        )
        return redirect(back)
    if made.pictures or made.papers or len(written) > 1:
        response = StreamingHttpResponse(zipped(written, made.files), content_type="application/zip")
        file = f"{name}.zip"
    else:
        [(file, content)] = written
        response = HttpResponse(content, content_type=form.mime)
    return _sent(response, file)
