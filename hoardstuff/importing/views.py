from dataclasses import dataclass, field

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext

from hoardstuff import extras, lookup
from hoardstuff.inventory import details, history
from hoardstuff.inventory.access import open_collection, owners_for
from hoardstuff.inventory.adding_views import adding_for
from hoardstuff.inventory.models import ADDS, Action
from hoardstuff.inventory.wording import counted, said
from hoardstuff.lists.keeping import seen_by
from hoardstuff.plugins import BadFile, Record, Status
from hoardstuff.plugins.loading import loaded
from hoardstuff.wishes import keeping as wishing
from hoardstuff.wishes.models import WishList

from . import NoTitle, read, restoring_views
from .models import Unfilled, Upload
from .saving import LET_GO, Known, bring_in, whose_in
from .spreadsheet import targets

MOST_FILES = 100  # what Django takes in one form
MOST_BYTES = 200 * 1024 * 1024
SHOWN = 100  # when there are too many to tick one by one
MOST_TICKED = 3000  # each is a field of the form: see DATA_UPLOAD_MAX_NUMBER_FIELDS
NO_LIST = gettext_lazy("No list")
# What a column can be besides a detail of the thing itself.
OTHER_COLUMNS = {
    "group": gettext_lazy("List or shelf"),
    "copies": gettext_lazy("Copies"),
    "location": gettext_lazy("Where it is"),
    "acquired_on": gettext_lazy("Got it on"),
    "store": gettext_lazy("Bought from"),
    "price": gettext_lazy("Paid"),
    "value": gettext_lazy("Worth now"),
    "valued_on": gettext_lazy("Valued on"),
    "notes": gettext_lazy("Notes"), "tags": gettext_lazy("Tags"), "rating": gettext_lazy("Your rating"),
    "review": gettext_lazy("Your review"),
}  # fmt: skip


@dataclass
class Found:
    """Everything in the files of one upload."""

    records: list[tuple[str, Record]] = field(default_factory=list)  # each with the key of its service
    problems: list[str] = field(default_factory=list)
    skipped: int = 0
    sources: list[str] = field(default_factory=list)  # names, to show
    headings: list[dict] = field(default_factory=list)  # a spreadsheet's columns
    title_missing: bool = False


def _kind_of(shelf) -> str:
    return shelf.type.lookup


def _read(upload: Upload, shelf) -> Found:
    found, one = Found(), len(upload.names) == 1
    for name, content in upload.contents():
        try:
            result = read(content, _kind_of(shelf), upload.columns if one else None)
        except NoTitle as exc:
            found.problems.append(str(exc) if one else f"{name}: {exc}")
            if one:
                found.title_missing = True
                found.headings = [{"name": name, "is": upload.columns.get(name, "") if upload.columns else ""}
                                  for name in exc.headings]  # fmt: skip
            continue
        except BadFile as exc:
            found.problems.append(str(exc) if one else f"{name}: {exc}")
            continue
        plugin = loaded().plugins.get(result.source)
        if plugin and _kind_of(shelf) not in plugin.kinds:
            found.problems.append(
                _("%(file)s is from %(plugin)s, which isn't for a collection like this one.")
                % {"file": name, "plugin": plugin.name}
            )
            continue
        source_name = plugin.name if plugin else _("a spreadsheet")
        if source_name not in found.sources:
            found.sources.append(source_name)
        found.records += [(result.source, record) for record in result.records]
        found.skipped += len(result.skipped)
        if one and not plugin:
            found.headings = [
                {"name": heading, "is": result.columns.get(heading, "")}
                for heading in [*result.columns, *result.unused]
            ]
    return found


def _theirs(record: Record, kind: str) -> bool:
    """Whether someone has this for sure, going by the file. What they read may well be borrowed."""
    return record.kind in ("", kind) and bool(record.owned or record.owned is None and record.status is None)


def _lists(found: Found, kind: str) -> list[dict]:
    """The lists in the files. One is ticked when the file says that they have something on it."""
    lists = {}
    for _name, record in found.records:
        row = lists.setdefault(
            record.group, {"key": record.group, "total": 0, "ticked": False, "fits": False, "wanted": True}
        )
        row["name"] = record.group or NO_LIST
        row["total"] += 1
        row["fits"] |= record.kind in ("", kind)
        row["ticked"] |= _theirs(record, kind)
        row["wanted"] &= not record.owned and record.status in (None, Status.WANTED)
    return sorted(lists.values(), key=lambda row: -row["total"])


def _to_choose(lists: list[dict]) -> bool:
    return len(lists) > 1 or any(not row["fits"] for row in lists)


def _choices(shelf) -> list[tuple[str, str]]:
    """What a column can be for this kind of collection."""
    known = {spec.path: spec.called for spec in details.fields_of(shelf)}
    names = {**known, **OTHER_COLUMNS}
    return [
        ("", _("Leave it out")),
        *((target, names[target]) for target in targets(_kind_of(shelf)) if target in names),
    ]


def upload(request, pk):
    """Choosing the files."""
    shelf = open_collection(request.user, pk, *ADDS)
    problem = ""
    if request.method == "POST":
        files = request.FILES.getlist("files")
        if not files:
            problem = _("Choose a file first.")
        elif sum(file.size for file in files) > MOST_BYTES:
            problem = _("That is more than 200 MB. Bring in fewer files at a time.")
        elif len(files) == 1 and (back := restoring_views.take(request.user, files[0], shelf)):
            return redirect(reverse("bring_back_check", args=[back.pk], query={"into": shelf.pk}))
        else:
            waiting = Upload(user=request.user, collection=shelf, names=[file.name[:200] for file in files])
            waiting.keep(files)
            waiting.save()
            return redirect("import_check", pk, waiting.pk)
    kind = _kind_of(shelf)
    services = [plugin for plugin in loaded().plugins.values() if plugin.reads_files and kind in plugin.kinds]
    services.sort(key=lambda plugin: plugin.name.lower())
    context = {"shelf": shelf, "services": services, "problem": problem, "most": MOST_FILES}
    return render(request, "import.html", context, status=400 if problem else 200)


def check(request, pk, upload):
    """Shows what is in the files, and brings it in once someone has said what they want."""
    shelf = open_collection(request.user, pk, *ADDS)
    waiting = get_object_or_404(Upload, pk=upload, user=request.user, collection=shelf)
    if "stop" in request.POST:
        waiting.discard()
        return redirect("item_find", pk)
    if "columns" in request.POST:
        meant = zip(request.POST.getlist("heading"), request.POST.getlist("is"), strict=False)
        waiting.columns = {heading: target for heading, target in meant if target}
        waiting.save()
        return redirect("import_check", pk, upload)
    try:
        found = _read(waiting, shelf)
    except FileNotFoundError as exc:
        raise Http404 from exc
    if "save" in request.POST and found.records:
        return _save(request, shelf, waiting, found)
    kind = _kind_of(shelf)
    lists, already = _lists(found, kind), Known(shelf, whose=whose_in(shelf, adding_for(request, shelf)))
    owners = owners_for(shelf, request.user)
    past = Known(shelf, whose=already.whose, among=LET_GO)
    ticking = 1 < len(found.records) <= MOST_TICKED
    started = {row["key"] for row in lists if row["ticked"]}
    asked = set(request.POST.getlist("one"))
    rows = []
    for number, (source, record) in enumerate(found.records):
        here = None if record.gone else already.take(source, record)
        gone = None if here else past.take(source, record)
        if "tick" in request.POST:  # without JavaScript, ticking a whole list loads the page again
            ticked = str(number) in asked or record.group == request.POST["tick"]
        else:
            ticked = not gone and bool(here or _theirs(record, kind) or record.gone and record.group in started)
        form = record.data.get("file") or record.data.get("format")
        rows.append({
            "record": record, "here": here, "gone": gone, "number": number, "ticked": ticked,
            "form": form if isinstance(form, str) else "",
        })  # fmt: skip
    context = {
        "shelf": shelf, "found": found, "lists": lists if _to_choose(lists) else [],
        "rows": rows if ticking else rows[:SHOWN], "more": 0 if ticking else max(0, len(rows) - SHOWN),
        "ticking": ticking, "unsaid": any(record.owned is None and record.status for _, record in found.records),
        "total": len(rows), "here": sum(bool(row["here"]) for row in rows),
        "gone": sum(bool(row["gone"]) for row in rows),
        "marked": _marked(found), "choices": _choices(shelf) if found.headings else [],
        "owners": owners if len(owners) > 1 < len(shelf.people) else [], "whose": adding_for(request, shelf),
        "looks_up": shelf.type.lookup in lookup.ASKS,
        "wishable": [row for row in lists if row["fits"] and row["wanted"] and not row["ticked"]]
        if extras.is_on("wish-lists")
        else [],
        "wish_lists": WishList.objects.filter(owner=request.user),
        "wish_name": (_("%(name)s I want") % {"name": said(shelf.type.name, shelf.type)})[:60],
        "tagged": len({tag.casefold() for _, record in found.records for tag in record.tags})
        if extras.is_on("lists")
        else 0,
    }  # fmt: skip
    return render(request, "import_check.html", context)


def _marked(found: Found) -> int:
    """How many are marked as owned, where the rest doesn't say. Goodreads is like that."""
    owned = [record.owned for _row, record in found.records]
    return sum(one is True for one in owned) if None in owned else 0


def _save(request, shelf, waiting: Upload, found: Found):
    rows = _lists(found, _kind_of(shelf))
    lists = {row["key"] for row in rows}
    wishes = set(request.POST.getlist("wish")) & lists if extras.is_on("wish-lists") else set()
    if "ticking" in request.POST:
        ticked = set(request.POST.getlist("one"))
        records = [one for number, one in enumerate(found.records) if str(number) in ticked]
        left = [one for number, one in enumerate(found.records) if str(number) not in ticked]
    else:
        wanted = (set(request.POST.getlist("list")) if _to_choose(rows) else lists) - wishes
        records = [(source, record) for source, record in found.records if record.group in wanted]
        left = found.records
    if "marked" in request.POST:
        records = [(source, record) for source, record in records if record.owned]
    if wishes:
        on = wishing.named(
            request.user,
            request.POST.get("wish_list", "").strip()
            or _("%(name)s I want") % {"name": said(shelf.type.name, shelf.type)},
        )
        wished = wishing.put(on, shelf.type, [record for _, record in left if record.group in wishes])
        messages.success(
            request,
            ngettext("%(wished)s wish added to %(on)s.", "%(wished)s wishes added to %(on)s.", wished)
            % {"wished": wished, "on": on}
            + seen_by(on),
        )
    if wishes and not records:
        waiting.discard()
        return redirect("wish_list", on.pk)
    if not records:
        messages.error(request, _("Tick something first."))
        return redirect("import_check", shelf.pk, waiting.pk)
    if "whose" in request.POST:
        offered = {str(person.pk) if person else "": person for person in owners_for(shelf, request.user)}
        owner = offered.get(request.POST["whose"], adding_for(request, shelf))
    else:
        owner = adding_for(request, shelf)
    with history.doing(request.user, Action.Kind.IMPORT) as done:
        outcome = bring_in(
            shelf, records, by=request.user, owner=owner, tagged="tagged" in request.POST and extras.is_on("lists")
        )
    if "look_up" in request.POST and shelf.type.lookup in lookup.ASKS:
        Unfilled.objects.bulk_create(
            [Unfilled(item=item, user=request.user) for item in outcome.added if not item.gone]
        )
    waiting.discard()
    history.tell(request, _told(shelf, outcome, "look_up" in request.POST), done)
    return redirect("collection", shelf.pk)


def _told(shelf, outcome, looks_up: bool) -> str:
    added, known, gone = len(outcome.added), outcome.known, outcome.gone
    text = [_("%(things)s added.") % {"things": counted(shelf.type, added)}]
    if known and outcome.updated:
        text.append(
            ngettext(
                "%(known)s was here already, and %(updated)s of those got something that was missing.",
                "%(known)s were here already, and %(updated)s of those got something that was missing.",
                known,
            )
            % {"known": known, "updated": outcome.updated}
        )
    elif known:
        text.append(ngettext("%(known)s was here already.", "%(known)s were here already.", known) % {"known": known})
    if gone:
        text.append(
            ngettext(
                "%(gone)s was left out, as sold, given away or lost.",
                "%(gone)s were left out, as sold, given away or lost.",
                gone,
            )
            % {"gone": gone}
        )
    if added and looks_up:
        text.append(
            _("Covers and missing details are being looked up. That goes on by itself, so you can leave this page.")
        )
    return " ".join(text)
