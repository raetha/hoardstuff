from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render

from hoardstuff import siteconfig
from hoardstuff.accounts.access import admin_required

from . import branding


def save_options(given, options: dict) -> None:
    """Saves a form with these settings on it."""
    for key, option in options.items():
        if option.pinned:
            continue
        value = given.get(key, "").strip()
        if option.kind == "secret":
            # An empty box means "keep what is saved", since the page never shows it.
            if f"{key}_clear" in given:
                siteconfig.save(key, "")
            elif value:
                siteconfig.save(key, value)
        elif option.kind == "switch":
            siteconfig.save(key, "true" if key in given else "")
        else:
            siteconfig.save(key, value or option.default)


def options_to_show(options: dict) -> list[dict]:
    """What _option.html needs for each of these settings."""
    current = siteconfig.values()
    return [
        {
            "option": option,
            "value": "" if option.kind == "secret" else current[key],
            "on": option.kind == "switch" and siteconfig.on(current[key]),
            "saved": bool(current[key]) and option.kind == "secret",
            "tail": current[key][-4:] if option.kind == "secret" and len(current[key]) > 12 else "",
        }
        for key, option in options.items()
    ]


@admin_required
def edit(request):
    # The others have a page of their own.
    shown = {key: option for key, option in siteconfig.OPTIONS.items() if option.group in ("server", "lookup")}
    if request.method == "POST":
        save_options(request.POST, shown)
        messages.success(request, "Settings saved.")
        return redirect("settings")
    rows = options_to_show(shown)
    groups = [
        ("This server", [r for r in rows if r["option"].group == "server"]),
        ("Looking things up", [r for r in rows if r["option"].group == "lookup"]),
    ]
    return render(request, "settings.html", {"groups": groups})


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
            messages.success(request, "Saved. This is how everyone sees it now.")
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
