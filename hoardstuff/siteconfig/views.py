from django.contrib import messages
from django.shortcuts import redirect, render

from hoardstuff import siteconfig
from hoardstuff.accounts.access import admin_required


@admin_required
def edit(request):
    # The https ones have a page of their own.
    shown = {key: option for key, option in siteconfig.OPTIONS.items() if option.group != "https"}
    if request.method == "POST":
        for key, option in shown.items():
            if option.pinned:
                continue
            value = request.POST.get(key, "").strip()
            if option.kind == "secret":
                # An empty box means "keep what is saved", since the page never shows it.
                if f"{key}_clear" in request.POST:
                    siteconfig.save(key, "")
                elif value:
                    siteconfig.save(key, value)
            elif option.kind == "switch":
                siteconfig.save(key, "true" if key in request.POST else "")
            else:
                siteconfig.save(key, value or option.default)
        messages.success(request, "Settings saved.")
        return redirect("settings")
    current = siteconfig.values()
    rows = [
        {
            "option": option,
            "value": "" if option.kind == "secret" else current[key],
            "on": option.kind == "switch" and siteconfig.enabled(key),
            "saved": bool(current[key]) and option.kind == "secret",
            "tail": current[key][-4:] if option.kind == "secret" and len(current[key]) > 12 else "",
        }
        for key, option in shown.items()
    ]
    groups = [
        ("This server", [r for r in rows if r["option"].group == "server"]),
        ("Looking things up", [r for r in rows if r["option"].group == "lookup"]),
    ]
    return render(request, "settings.html", {"groups": groups})
