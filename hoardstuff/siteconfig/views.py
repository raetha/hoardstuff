from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.db import connection
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache

from hoardstuff import siteconfig
from hoardstuff.accounts.access import admin_required
from hoardstuff.market import catalog
from hoardstuff.plugins import running

from . import branding, structure


def _of(group: str) -> dict:
    return {key: option for key, option in siteconfig.OPTIONS.items() if option.group == group}


def save_rows(request, group: str) -> None:
    save_options(request, _of(group))


def save_options(request, options: dict) -> None:
    for key, option in options.items():
        if option.pinned:
            continue
        value = request.POST.get(key, "").strip()
        was = request.POST.get(f"{key}_was")
        if was is not None and was == (value if option.kind != "switch" else "true" if key in request.POST else ""):
            if _shown(option, siteconfig.values()[key]) != was:
                continue  # someone else changed it while this page was open, and this person didn't
        if option.kind == "secret":
            # An empty box means "keep what is saved", since the page never shows it.
            if f"{key}_clear" in request.POST:
                siteconfig.save(key, "")
            elif value:
                siteconfig.save(key, value)
        elif option.kind == "switch":
            siteconfig.save(key, "true" if key in request.POST else "")
        elif option.kind != "choice" or value in dict(option.choices):
            siteconfig.save(key, value or option.default)


def _shown(option, value: str) -> str:
    """What the page sends for this value if nobody touches it."""
    return value if option.kind != "switch" else "true" if siteconfig.on(value) else ""


def rows(group: str) -> list[dict]:
    return option_rows(_of(group))


def option_rows(options: dict) -> list[dict]:
    """What _setting.html shows for each option."""
    current = siteconfig.values()
    return [
        {
            "option": option,
            "value": "" if option.kind == "secret" else current[key],
            "on": option.kind == "switch" and siteconfig.on(current[key]),
            "was": "" if option.kind == "secret" else _shown(option, current[key]),
            "saved": bool(current[key]) and option.kind == "secret",
            "tail": current[key][-4:] if option.kind == "secret" and len(current[key]) > 12 else "",
        }
        for key, option in options.items()
    ]


@admin_required
def edit(request):
    # The other groups have a page of their own.
    if request.method == "POST":
        save_rows(request, "server")
        messages.success(request, _("Settings saved."))
        return redirect("settings")
    about = {"rows": rows("server"), "has_sight": running.sight() is not None, "updates": catalog.updates()}
    return render(request, "settings.html", about)


def _save_look(request) -> dict[str, str]:
    """Saves the colours and logos if all of them can be used, and otherwise says what is wrong with which."""
    wrong, found, pictures = {}, {}, {}
    for mode in branding.MODES:
        for part in branding.PARTS:
            key = f"{mode}_{part}"
            if not siteconfig.OPTIONS[key].pinned and key in request.POST:
                try:
                    found[key] = branding.check_color(request.POST[key], mode, part)
                except branding.BadLook as error:
                    wrong[key] = str(error)
        key = f"{mode}_logo"
        if key in request.FILES:
            try:
                pictures[mode] = branding.read_logo(request.FILES[key])
            except branding.BadLook as error:
                wrong[key] = str(error)
        elif f"{key}_clear" in request.POST:
            pictures[mode] = None
    if wrong:
        return wrong
    if not siteconfig.OPTIONS["site_colors"].pinned:
        found["site_colors"] = "true" if "site_colors" in request.POST else ""
    for key, value in found.items():
        siteconfig.save(key, value)
    for mode, picture in pictures.items():
        branding.save_logo(mode, picture)
    return {}


@admin_required
def look(request):
    wrong = {}
    if request.method == "POST":
        wrong = _save_look(request)
        if not wrong:
            messages.success(request, _("Saved. This is how everyone sees it now."))
            return redirect("look")
    current = siteconfig.values()
    if wrong:
        current |= {key: request.POST[key] for key in current if key in request.POST}
        current["site_colors"] = "true" if "site_colors" in request.POST else ""
    modes = [
        {
            "key": mode,
            "colors": [
                {"option": siteconfig.OPTIONS[key], "value": current[key], "wrong": wrong.get(key)}
                for key in (f"{mode}_{part}" for part in branding.PARTS)
            ],
            "logo": siteconfig.OPTIONS[f"{mode}_logo"],
            "saved": siteconfig.get(f"{mode}_logo"),
            "wrong": wrong.get(f"{mode}_logo"),
        }
        for mode in branding.MODES
    ]
    switch = siteconfig.OPTIONS["site_colors"]
    page = {"switch": switch, "on": siteconfig.on(current["site_colors"]), "modes": modes, "wrong": wrong}
    return render(request, "look.html", page)


@login_not_required
def logo(request, name):
    """Anyone may see it: it is on the sign-in page."""
    picture = branding.open_logo(name)
    if picture is None:
        raise Http404
    # A new logo gets a new name, so a browser can keep this one.
    headers = {"Cache-Control": "public, max-age=31536000, immutable"}
    return FileResponse(picture, content_type="image/png", headers=headers)


DATABASES = {"sqlite": "SQLite", "postgresql": "PostgreSQL", "mysql": "MariaDB"}


@never_cache
@admin_required
def database(request):
    """Whether the database is as this version expects, and a way to have it put right."""
    from hoardstuff.backups import making

    if request.method == "POST":
        making.before_an_update(repairs=True)
        if structure.repair():
            messages.warning(request, _("What could be repaired safely is done. The rest is below."))
        else:
            messages.success(request, _("Repaired. The database is as it should be."))
        return redirect("database")
    found = structure.check()
    return render(
        request,
        "database.html",
        {
            "kind": DATABASES[connection.vendor],
            "found": found,
            "can_repair": any(one.fixable for one in found),
            "unknown": found and structure.unknown_steps(),
        },
    )
