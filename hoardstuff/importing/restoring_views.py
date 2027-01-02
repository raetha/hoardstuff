"""The pages for bringing an export back: choosing the file, saying where each collection goes, and what came of it."""

from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache

from hoardstuff.inventory.models import ADDS, Collection
from hoardstuff.inventory.wording import counted, said
from hoardstuff.plugins import BadFile

from . import bringing_back, receiving
from .models import Restoring
from .reading import Export
from .restoring import MOST_NAMED, NEW, Sharing, is_mine, specs_of, type_here


def _keep(user, file) -> Restoring:
    waiting = Restoring(user=user)
    waiting.keep([file])
    waiting.save()
    return waiting


def _only(waiting: Restoring) -> None:
    """Only the last one that someone chose waits."""
    for old in Restoring.objects.filter(user=waiting.user).exclude(pk=waiting.pk):
        if not old.under_way:
            old.discard()


def take(user, file, shelf) -> Restoring | None:
    """Keeps a file that someone chose for one collection, if it is an export with a collection like that in it."""
    waiting = _keep(user, file)
    try:
        with Export(waiting.path) as export:
            if any(_type_of(part) == shelf.type for part in export.shelves):
                _only(waiting)
                return waiting
    except BadFile:
        pass  # whoever reads the other lists says what is wrong with it
    waiting.discard()
    file.seek(0)
    return None


def _type_of(part):
    return type_here(part.part("type"), specs_of(part, own=False))


@never_cache
def bring_back(request):
    """Choosing the file."""
    under_way = next((one for one in Restoring.objects.filter(user=request.user) if one.under_way), None)
    if under_way:
        return redirect("bring_back_check", under_way.pk)
    problem = ""
    if request.method == "POST":
        file = request.FILES.get("file")
        if getattr(request, "no_room", False):
            problem = _("There isn't enough room on the server's disk for this file.")
        elif not file:
            problem = _("Choose a file first.")
        else:
            waiting = _keep(request.user, file)
            try:
                Export(waiting.path).close()
            except BadFile as exc:
                problem = str(exc)
                waiting.discard()
            else:
                _only(waiting)
                return redirect("bring_back_check", waiting.pk)
    context = {"problem": problem, "most": receiving.MOST // 1024**3}
    return render(request, "bring_back.html", context, status=400 if problem else 200)


@never_cache
def bring_back_check(request, pk):
    """Shows what is in the file, then how far it is, then what came of it."""
    waiting = get_object_or_404(Restoring, pk=pk, user=request.user)
    if waiting.asked is not None:
        if "done" in request.POST and not waiting.under_way:
            waiting.discard()
            return redirect("home")
        return render(request, "bring_back_result.html", {"waiting": waiting, **_told(waiting)})
    if "stop" in request.POST:
        waiting.discard()
        return redirect("bring_back")
    try:
        with Export(waiting.path) as export:
            rows = _rows(request, export)
            problem = ""
            if "save" in request.POST:
                into = {row["at"]: row["chosen"] for row in rows if row["chosen"]}
                document = export.document
                if into or document.parts("wish_lists") or document.true("everything"):
                    waiting.asked = {
                        "into": into,
                        "share": "share" in request.POST,
                        "settings": "settings" in request.POST,
                    }
                    waiting.save()
                    bringing_back.begin(waiting)
                    return redirect("bring_back_check", pk)
                problem = _("Choose a place for at least one collection.")
            context = {
                "rows": rows, "export": export.document, "problem": problem,
                "made_at": export.document.moment("made_at"), "by": export.document.text("exported_by", 80),
                "lists": len(export.document.parts("lists")), "wish_lists": len(export.document.parts("wish_lists")),
                "people": Sharing(request.user).everyone(export),
                "bare": export.zip is None, "new": NEW, "share": "share" in request.POST,
                "settings": bool(export.document.part("settings")),
                "bring_settings": request.method != "POST" or "settings" in request.POST,
            }  # fmt: skip
    except (BadFile, FileNotFoundError) as exc:
        raise Http404 from exc
    return render(request, "bring_back_check.html", context, status=400 if problem else 200)


def _rows(request, export: Export) -> list[dict]:
    """Each collection in the file, with where it can go and what is chosen or likely."""
    here = list(Collection.objects.visible_to(request.user).with_people())
    asked, rows, used = request.GET.get("into", ""), [], set()
    for number, part in enumerate(export.shelves):
        kind, name = _type_of(part), part.text("name", 80)
        fits = [shelf for shelf in here if kind and shelf.type_id == kind.pk]
        for shelf in fits:
            shelf.only_said = shelf.role_of(request.user) not in ADDS
        offered = {NEW, "", *(str(shelf.pk) for shelf in fits)}
        same = [shelf for shelf in fits if shelf.name.casefold() == name.casefold() and shelf.pk not in used]
        # One's own before someone else's of the same name.
        same.sort(key=lambda shelf: ((shelf.owner_id == request.user.pk) != is_mine(export, part), shelf.pk))
        mine = is_mine(export, part)
        if request.method == "POST":
            chosen = request.POST.get(f"into-{number}", "")
        elif asked in offered and asked not in ("", NEW):
            chosen = asked
        elif asked:
            chosen = ""  # it was opened from one collection, for that one
        else:
            chosen = str(same[0].pk) if same else NEW if mine else ""
            used |= {same[0].pk} if same else set()
        things = part.parts("items")
        rows.append({
            "at": str(number), "name": name, "fits": fits, "chosen": chosen if chosen in offered else "",
            "things": counted(kind, len(things)) if kind else len(things),
            "type": said(kind.name, kind) if kind else part.part("type").text("name", 60),
            "owner": "" if mine else part.text("owner", 80),
            "new_type": kind is None,
        })  # fmt: skip
    return rows


def _told(waiting: Restoring) -> dict:
    outcome = waiting.outcome or {}
    seen = {shelf.pk for shelf in Collection.objects.visible_to(waiting.user)}
    named = {name: outcome.get(name, [])[:MOST_NAMED] for name in ("failed", "refused", "lost")}
    return {
        "outcome": outcome, "shelves": [(pk, name) for pk, name in outcome.get("shelves", []) if pk in seen],
        **named, "more_failed": len(outcome.get("failed", [])) - len(named["failed"]),
        "more_refused": len(outcome.get("refused", [])) - len(named["refused"]),
    }  # fmt: skip
