from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache

from hoardstuff import https, siteconfig
from hoardstuff.accounts.access import admin_required

from . import certificate, lets_encrypt

MAX_UPLOAD = 200_000
CHECKS = {"url": https.web_address, "trusted_proxies": lambda value: " ".join(map(_short, https.networks(value)))}


def _short(network) -> str:
    return str(network.network_address) if network.num_addresses == 1 else str(network)


def _save(request) -> str:
    """Saves the plain settings, and returns what is wrong with them, if anything."""
    found = {}
    for key, tidy in CHECKS.items():
        if not siteconfig.OPTIONS[key].pinned and key in request.POST:
            try:
                found[key] = tidy(request.POST[key])
            except ValueError as error:
                return str(error)
    for key, value in found.items():
        siteconfig.save(key, value)
    if "url" in found:
        lets_encrypt.look_now()  # the certificate may have to be for another name now
    if "proxies" in request.POST and not siteconfig.OPTIONS["log_requests"].pinned:
        siteconfig.save("log_requests", "true" if "log_requests" in request.POST else "")
    return ""


def _upload(request) -> None:
    given = [request.FILES.get(name) for name in ("certificate", "key")]
    if not given[0]:
        raise certificate.Unusable(_("Choose the certificate's file."))
    if any(file and file.size > MAX_UPLOAD for file in given):
        raise certificate.Unusable(_("That file is too large for a certificate."))
    chain = given[0].read()
    details = certificate.save(chain, given[1].read() if given[1] else chain, certificate.UPLOADED)
    siteconfig.save("lets_encrypt", "")
    messages.success(
        request, _("HoardStuff now has a certificate for %(names)s.") % {"names": ", ".join(details.names)}
    )


def form_refused(request, reason=""):
    """What Django shows when a form doesn't seem to come from this site. A proxy that isn't set up yet does that."""
    return render(request, "form_refused.html", status=403)


@never_cache
@admin_required
def edit(request):
    options = siteconfig.OPTIONS
    if request.method == "POST":
        action = request.POST.get("action")
        fixed = certificate.outside() or bool(options["lets_encrypt"].pinned)
        if action in ("upload", "ask", "remove") and fixed:
            messages.error(request, _("The certificate is set in the container, so it can't be changed here."))
        elif action == "upload":
            try:
                _upload(request)
            except certificate.Unusable as error:
                messages.error(request, str(error))
        elif action == "ask":
            if problem := lets_encrypt.problem_with(https.host()):
                messages.error(request, problem)
            else:
                siteconfig.save("lets_encrypt", "true")
                lets_encrypt.ask()
        elif action == "remove":
            siteconfig.save("lets_encrypt", "")
            if not options["https_only"].pinned:
                siteconfig.save("https_only", "")
            certificate.remove()
            messages.success(request, _("Certificate removed. HoardStuff no longer answers over https by itself."))
        elif action == "https_only" and not options["https_only"].pinned:
            # Only from a page that is open over https, which proves that everyone sent there arrives.
            on = "https_only" in request.POST and request.is_secure()
            siteconfig.save("https_only", "true" if on else "")
            messages.success(request, _("Saved."))
        elif error := _save(request):
            messages.error(request, error)
        else:
            messages.success(request, _("Saved."))
        return redirect("https")
    current = siteconfig.values()
    host, details, state = https.host(), certificate.current(), certificate.state()
    return render(
        request,
        "https.html",
        {
            "options": options,
            "current": current,
            "https_only": siteconfig.on(current["https_only"]),
            "log_requests": siteconfig.on(current["log_requests"]),
            "renewing": siteconfig.on(current["lets_encrypt"]) and not certificate.outside(),
            "host": host,
            "certificate": details,
            "uncovered": bool(host and details and not details.covers(host)),
            "outside": certificate.outside(),
            "fixed": certificate.outside() or bool(options["lets_encrypt"].pinned),
            "ours": state.get("source") == certificate.LETS_ENCRYPT,
            "error": state.get("error"),
            "asking": lets_encrypt.asking(),
            "own_service": lets_encrypt.directory() != lets_encrypt.DIRECTORY,
        },
    )
