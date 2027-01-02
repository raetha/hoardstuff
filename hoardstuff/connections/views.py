from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _

from hoardstuff import needs, packages, siteconfig
from hoardstuff.inventory import values
from hoardstuff.plugins import fetched, running
from hoardstuff.siteconfig.views import option_rows, save_options

from . import SETTINGS, earlier, own, server_has, variables
from . import sources as known
from .models import Connection

ALL = ("refresh_days", "price_days", "lookup_contact")  # what counts for every source


def _is_on(plugin, has_key: bool, user) -> tuple[bool, str]:
    """Whether a source is asked for this person, and why."""
    wants = plugin.lookup_key
    if not wants:
        return True, _("No key needed")
    if wants.personal:
        if own(plugin.key, user):
            return True, _("With your own key")
    elif has_key:
        return True, _("This server has a key")
    elif found := earlier(plugin.key, user):
        return True, _("With a key from %(family)s") % {"family": found.family} if found.family else _(
            "With your own key"
        )
    if not wants.needed:
        return True, _("Works without a key")
    if plugin.ready():
        return True, _("With the account you linked")
    return False, _("Needs a key of your own") if wants.personal else _("Needs a key")


def _shareable(service: str, user) -> bool:
    """Whether this person can make a key the server's."""
    names = [name for name in SETTINGS.get(service, ()) if name]
    pinned = any(siteconfig.OPTIONS[name].pinned for name in names)
    return bool(user.is_staff and names and not pinned and not server_has(service))


def _older(service: str, user) -> list[dict]:
    """The keys this person can still do something about, from when people and families had their own."""
    found = [(held, True) for held in Connection.objects.filter(service=service, user=user)]
    for held in Connection.objects.filter(
        service=service, family__kind="family", family__people__user=user, family__people__manager=True
    ).select_related("family"):
        # What another manager may have entered isn't one person's to hand out to everyone.
        found.append((held, not held.family.people.filter(manager=True).exclude(user=user).exists()))
    can_share = _shareable(service, user)
    return [{"held": held, "share": can_share and theirs} for held, theirs in found]


def _row(source, user) -> dict:
    """A source, with what this person can fill in for it."""
    plugin, wants = source.plugin, source.plugin.lookup_key
    names = [name for name in SETTINGS.get(plugin.key, ()) if name]
    row = {"source": source, "names": names}
    has_key = False
    if wants and wants.personal:
        row["own"] = kept = own(plugin.key, user)
        row["tail"] = kept.secret[-4:] if kept and len(kept.secret) > 12 else ""
    elif wants:
        has_key = server_has(plugin.key)
        row["older"] = _older(plugin.key, user)
        row["used"] = not has_key
        if user.is_staff:
            row["rows"] = option_rows({name: siteconfig.OPTIONS[name] for name in names})
            row["variables"] = [] if names else variables(plugin.key)[0 if wants.has_id else 1 :]
    row["on"], row["why"] = _is_on(plugin, has_key, user)
    return row


def _save_own(request, plugin) -> bool:
    """Keeps or forgets this person's own key. False when half of it is missing, which it says."""
    box = f"own-{plugin.key}"
    given, secret = (request.POST.get(name, "").strip() for name in (f"{box}-id", box))
    mine = Connection.objects.filter(service=plugin.key, user=request.user)
    if f"{box}_clear" in request.POST:
        mine.delete()
        values.key_changed(plugin.key, request.user)
        return True
    kept = mine.first() or Connection(service=plugin.key, user=request.user)
    client = given or kept.settings.get("id", "")
    if not secret and client == kept.settings.get("id", ""):
        return True  # an empty box keeps what is saved
    kept.settings, kept.secret = {**kept.settings, "id": client}, secret or kept.secret
    if not kept.secret or (plugin.lookup_key.has_id and not client):
        messages.error(request, _("%(name)s needs both the client ID and the client secret.") % {"name": plugin.name})
        return False
    kept.save()
    values.key_changed(plugin.key, request.user)
    return True


def _share(service: str, held) -> None:
    """Makes someone's key the server's."""
    for name, value in zip(SETTINGS[service], (held.settings.get("id", ""), held.secret), strict=True):
        if name:
            siteconfig.save(name, value)
    held.delete()


def _settle_older(request, service: str, older: list[dict]) -> None:
    """Makes an older key the server's, or removes it, as was ticked."""
    for row in older:
        held = row["held"]
        if row["share"] and f"share-{held.pk}" in request.POST and not server_has(service):
            _share(service, held)
        elif f"remove-{held.pk}" in request.POST:
            held.delete()


def _save(request, rows: list[dict]) -> bool:
    if request.user.is_staff:
        names = {*ALL, *(name for row in rows for name in row["names"])}
        save_options(request, {key: option for key, option in siteconfig.OPTIONS.items() if key in names})
    fine = True
    for row in rows:
        plugin = row["source"].plugin
        if "own" in row:
            fine = _save_own(request, plugin) and fine
        _settle_older(request, plugin.key, row.get("older", []))
    return fine


def _fetched(kind) -> list[dict]:
    """The files that plugins need. They come by themselves, to a server where someone has what they are for."""
    found = []
    for key, installed in running.loaded().items():
        if kind and kind not in packages.with_plugin(key):
            continue
        for file in fetched.files_of(installed):
            says, needed = installed.feature.fetched[file.name], file.needed
            name = installed.words.gettext(file.spec["name"])
            found.append({
                "about": says["about"], "says": says["here" if file.is_here else "not_here"],
                "needs": [{"name": name, "needs": needed.said, "fits": needed.fits()}],
            })  # fmt: skip
    return found


def sources(request):
    """Where details and prices come from, and which of those are on. Whoever runs the server enters its keys here,
    and everyone their own for the few services that want that. Only what is on the page is saved, since it can be
    narrowed to one type."""
    kind, kinds = known.choices(request.GET.get("type", ""))
    parts = [(name, [_row(source, request.user) for source in found]) for name, found in known.sections(kind)]
    rows = [row for _name, found in parts for row in found]
    if request.method == "POST":
        if _save(request, rows):
            messages.success(request, _("Settings saved."))
        return redirect(reverse("sources", query={"type": kind} if kind else None))
    page = {
        "parts": parts, "kind": kind, "kinds": kinds,
        "all": option_rows({key: siteconfig.OPTIONS[key] for key in ALL}) if request.user.is_staff else [],
        "fetched": _fetched(kind) if request.user.is_staff else [],
        "free": needs.size(needs.room(), up=False),
        "can_save": request.user.is_staff or any("own" in row or row.get("older") for row in rows),
    }  # fmt: skip
    return render(request, "sources.html", page)
