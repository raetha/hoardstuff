"""The pages of the marketplace, for whoever runs the server."""

import logging

from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from hoardstuff import TESTS, extras, packages, siteconfig
from hoardstuff.accounts.access import admin_required, confirm_first
from hoardstuff.inventory import collecting
from hoardstuff.inventory.models import Collection, CollectionType
from hoardstuff.inventory.wording import of_package
from hoardstuff.lookup.http import SourceError
from hoardstuff.packages import installed
from hoardstuff.plugins import working
from hoardstuff.scans import waiting

from . import arriving, catalog, leftovers, listing, updates

log = logging.getLogger(__name__)


def _go_on(request, to: str, *args):
    """To a page, once HoardStuff has started again when it has to."""
    if not packages.changing():
        return redirect(to, *args)
    updates.start_again()
    request.session["packages_next"] = [to, *args]
    return redirect("packages_wait")


@never_cache
@admin_required
def wait(request):
    """Goes on by itself as soon as this answers from a process that knows the packages of now."""
    if not packages.changing():
        return redirect(*request.session.pop("packages_next", ["packages"]))
    answer = render(request, "packages_wait.html", {"by_itself": updates.can_start_again()})
    messages.get_messages(request).used = False  # what was done is also said on the page after this one
    return answer


def _own_types(words: list[str], state: str) -> list[CollectionType]:
    """The types that people here made, which are no packages."""
    made = [kind for kind in collecting.everything() if not kind.builtin]
    return [
        kind
        for kind in made
        if all(packages.plain(word) in packages.plain(kind.name) for word in words)
        and {"on": kind.offered, "off": not kind.offered, "new": False}.get(state, True)
    ]


@never_cache
@admin_required
def every(request):
    entries = catalog.every()
    asked = request.GET.get("q", "")[:100]
    section = request.GET.get("section", "") if request.GET.get("section") in catalog.SECTIONS else ""
    state = request.GET.get("state", "") if request.GET.get("state") in catalog.STATES else ""
    found = [one for one in entries if one.matches(asked.split()) and one.is_now(state)]
    parts = [
        (
            label,
            catalog.nested([one for one in found if one.section == key]),
            _own_types(asked.split(), state) if key == "collections" else [],
        )
        for key, label in catalog.SECTIONS.items()
        if section in ("", key)
    ]
    about = {
        "parts": [part for part in parts if part[1] or part[2]],
        "sections": catalog.SECTIONS.items(), "section": section,
        "states": catalog.STATES.items(), "state": state, "asked": asked, "list": listing.latest(),
        "updates": [one for one in entries if one.update and one.on and not one.held],
        "looks": siteconfig.on(siteconfig.get("marketplace")), "changing": packages.changing(),
        "tests": TESTS, "left": leftovers.of_nobody(entries),
    }  # fmt: skip
    return render(request, "packages.html", about)


@admin_required
@require_POST
def look(request):
    """Asks the marketplace for its list now."""
    try:
        listing.get()
        messages.success(request, _("This is what the marketplace has now."))
    except SourceError as error:
        messages.error(request, str(error))
    return redirect("packages")


def _entry(key: str) -> catalog.Entry:
    if (entry := catalog.entry(key)) is None:
        raise Http404
    return entry


def _collections_of(entry: catalog.Entry) -> int:
    return Collection.everything.filter(type__slug=entry.key, type__builtin=True).count() if entry.is_type else 0


def _versions(entry: catalog.Entry) -> list[dict]:
    """The other versions that one can go to, the newest first. Those in the data folder need no internet."""
    now = entry.here.spec["version"] if entry.here else ""
    numbers = {version for _section, version, _folder in installed.there().get(entry.key, ())}
    if included := packages.INCLUDED_VERSIONS.get(entry.key):
        numbers.add(included)
    says = {}
    for version in entry.listed.versions if entry.listed else ():
        says[version.number] = version.changes
        if version.fits:
            numbers.add(version.number)
    return [
        {"number": number, "changes": says.get(number, "")}
        for number in sorted(numbers - {now}, key=installed.number, reverse=True)
    ]


@never_cache
@admin_required
def one(request, key):
    entry = _entry(key)
    about = {
        "one": entry, "along": catalog.going_along(entry), "versions": _versions(entry),
        "collections": _collections_of(entry),
        "kept": entry.kept(request.user), "can_remove": _can_remove(entry),
        "last_run": working.last_run(key) if entry.on else None,
        "number": entry.here.spec["version"] if entry.here else getattr(entry.listed.newest, "number", ""),
        "changes": entry.update.changes if entry.update else "", "needs": catalog.needed_by(entry),
        "within": [other for other in catalog.every() if other.of == key],
    }  # fmt: skip
    return render(request, "package.html", about)


def _turn(entry: catalog.Entry, on: bool) -> None:
    if entry.extra:
        if entry.extra.pinned:
            raise arriving.Refused(_("This server's configuration decides that."))
        extras.turn(entry.key, on)
    elif entry.is_type:
        CollectionType.objects.filter(slug=entry.key, builtin=True).update(offered=on)
    elif entry.on != on:
        installed.choose(off={entry.key: not on})


def _get(entry: catalog.Entry, number: str = "") -> None:
    package = arriving.from_marketplace(entry.key, number)
    log.warning("version %s of the package %s was added", package.spec["version"], package.key)


def _use(entry: catalog.Entry) -> None:
    """Turns it on, and gets it first when it isn't here."""
    if entry.here:
        _turn(entry, True)
        return
    _get(entry)
    CollectionType.objects.filter(slug=entry.key, builtin=True).update(offered=True)
    installed.choose(off={entry.key: False})


def _to_version(entry: catalog.Entry, number: str) -> None:
    """Goes to that version and stays there, unless it is the newest."""
    if number not in [version["number"] for version in _versions(entry)]:
        raise arriving.Refused(_("That version isn't there any more."))
    here = {version for _section, version, _folder in installed.there().get(entry.key, ())}
    if number not in here and number != packages.INCLUDED_VERSIONS.get(entry.key):
        _get(entry, number)
    newest = entry.listed.newest.number if entry.listed and entry.listed.newest else entry.here.spec["version"]
    behind = installed.number(number) < max(installed.number(newest), installed.number(entry.here.spec["version"]))
    installed.choose(held={entry.key: number if behind else None})


def _can_remove(entry: catalog.Entry) -> bool:
    """One that came with HoardStuff can only be turned off."""
    return bool(entry.here and not entry.extra and entry.key not in packages.INCLUDED_VERSIONS)


def _off(request, entry: catalog.Entry) -> str:
    """Turns it off, and deletes what people kept with it only for whoever chose that. Says what was done."""
    _turn(entry, False)
    if request.POST.get("data") != "delete":
        return _("%s is turned off. What people kept with it is still there.")
    _clear(request, entry)
    return _("%s is turned off, and what people kept with it is deleted.")


def _clear(request, entry: catalog.Entry) -> None:
    leftovers.clear(entry)
    log.warning("%r deleted what was kept with %s", request.user.username, entry.key)


def _remove(entry: catalog.Entry) -> None:
    if _collections_of(entry):
        raise arriving.Refused(_("There are still collections of this type, also in the bin. Delete those first."))
    CollectionType.objects.filter(slug=entry.key, builtin=True).delete()
    installed.remove(entry.key)
    installed.choose(off={entry.key: False})


@admin_required
@require_POST
@confirm_first(back="packages")
def change(request, key):
    """What the buttons on the page of a package do."""
    entry, to = _entry(key), ("package", key)
    what = request.POST.get("do", "")
    try:
        if what in ("on", "get"):
            ticked = [one for one in catalog.going_along(entry) if one.key in request.POST.getlist("along")]
            needed = catalog.needed_by(entry)
            for one in [*([needed] if needed else []), entry, *ticked]:
                _use(one)
            messages.success(request, _("%s is in use.") % entry.name)
            if on_to := waiting.back_to(request.POST):
                to = (on_to,)
        elif what == "off" and entry.here:
            messages.success(request, _off(request, entry) % entry.name)
        elif what == "clear" and not entry.on:
            _clear(request, entry)
            messages.success(request, _("What was left of %s is deleted.") % entry.name)
        elif what == "update" and entry.update:
            _get(entry)
            installed.choose(held={key: None})
            messages.success(request, _("%s is updated.") % entry.name)
        elif what == "version" and entry.here:
            _to_version(entry, request.POST.get("number", ""))
            messages.success(request, _("%s is changed to that version.") % entry.name)
        elif what == "remove" and _can_remove(entry):
            _remove(entry)
            if request.POST.get("data") == "delete":
                _clear(request, entry)
            messages.success(request, _("%s is removed.") % entry.name)
            to = ("packages",)
    except (arriving.Refused, SourceError) as error:
        messages.error(request, " ".join([str(error), *getattr(error, "problems", ())]))
    return _go_on(request, *to)


@admin_required
@require_POST
@confirm_first(back="packages")
def clear_left(request):
    """Deletes what is left of something that was removed from this server, and so has no page to do it on."""
    entries, key = catalog.every(), request.POST.get("key", "")
    if key in leftovers.of_nobody(entries):
        leftovers.clear_of_nobody(key, entries)
        log.warning("%r deleted what was left of %s", request.user.username, key)
        messages.success(request, _("What was left of %s is deleted.") % key)
    return redirect("packages")


@admin_required
@require_POST
@confirm_first(back="packages")
def update_all(request):
    """Every update that the page showed. One that came since isn't among them, since nobody saw what it asks."""
    shown, done = {*request.POST.getlist("shown")}, []
    for entry in catalog.updates():
        if f"{entry.key} {entry.update.number}" not in shown:
            continue
        try:
            _get(entry, entry.update.number)
            done.append(entry.name)
        except (arriving.Refused, SourceError) as error:
            messages.error(request, f"{entry.name}: {error}")
    if done:
        installed.tidy()
        messages.success(request, _("Updated: %s.") % ", ".join(done))
    return _go_on(request, "packages")


@admin_required
@require_POST
@confirm_first(back="packages")
def own_type(request, pk):
    """Whether new collections can be of a type that someone here made."""
    kind = get_object_or_404(CollectionType, pk=pk, builtin=False)
    kind.offered = request.POST.get("do") == "on"
    kind.save(update_fields=["offered"])
    text = _("%s is in use.") if kind.offered else _("%s is turned off. Collections of it stay as they are.")
    messages.success(request, text % kind.name)
    return redirect("packages")


@never_cache
@admin_required
@confirm_first(back="packages_several")
def several(request):
    """Many at once, by ticks."""
    if request.method == "POST":
        ticked, was = {*request.POST.getlist("ticked")}, {*request.POST.getlist("was")}
        for kind in CollectionType.objects.filter(builtin=False):
            if (key := f"own:{kind.pk}") in ticked ^ was:
                kind.offered = key in ticked
                kind.save(update_fields=["offered"])
        along = catalog.turn(ticked, was)
        messages.success(request, _("Saved."))
        if along:
            text = _("These go with what you ticked and are turned off: %s. You can turn them on here.")
            messages.info(request, text % ", ".join(one.name for one in along))
        return _go_on(request, "packages")
    here = [one for one in catalog.every() if one.here and not (one.extra and one.extra.pinned)]
    kinds = collecting.everything()
    totals = {kind.slug: kind.total for kind in kinds if kind.builtin}
    about = {
        "types": [(one, totals.get(one.key, 0)) for one in here if one.is_type],
        "made": [kind for kind in kinds if not kind.builtin],
        "more": [
            (_("Within a type") if key == "collections" else name, found)
            for key, name in catalog.SECTIONS.items()
            if (found := [(one, one.kept(request.user)) for one in here if one.section == key and not one.is_type])
        ],
    }
    return render(request, "packages_several.html", about)


@never_cache
@admin_required
@confirm_first(back="package_add")
def add(request):
    """A package from a file."""
    refused = None
    if request.method == "POST":
        file = request.FILES.get("file")
        try:
            if not file:
                raise arriving.Refused(_("Choose a file first."))
            if file.size > arriving.MOST:
                raise arriving.Refused(_("There is far more in this file than a package has."))
            package = arriving.take(file.read(), trusted="trusted" in request.POST)
            who, where = request.user.username, request.META.get("REMOTE_ADDR")
            log.warning("%r added the package %s (%s) from %s", who, package.key, package.origin, where)
            installed.choose(off={package.key: False}, held={package.key: None})
            messages.success(request, _("%s is added.") % of_package(package, package.spec["name"]))
            return _go_on(request, "package", package.key)
        except arriving.Refused as error:
            refused = error
    about = {"refused": refused, "allows": installed.allows_unsigned()}
    return render(request, "package_add.html", about, status=400 if refused else 200)
