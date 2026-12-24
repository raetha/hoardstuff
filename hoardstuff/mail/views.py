from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache

from hoardstuff import https, languages, mail, siteconfig
from hoardstuff.accounts import guesses
from hoardstuff.accounts.access import admin_required
from hoardstuff.plugins.web import ServiceError
from hoardstuff.siteconfig.views import rows, save_rows
from hoardstuff.sso import openid

from . import google

GROUPS = ("mail", "mail_google", "mail_server")


def _wrong(given: dict[str, str]) -> str:
    port = given.get("mail_port", "")
    if port and not (port.isascii() and port.isdigit() and 0 < int(port) < 65536):
        return _("The port has to be a number, such as 587.")
    if sender := given.get("mail_from", ""):
        try:
            validate_email(sender)
        except ValidationError:
            return _("“Send from” has to be one email address, such as hoard@example.org.")
    return ""


def _test(request) -> None:
    to = request.POST.get("to", "").strip()
    try:
        validate_email(to)
    except ValidationError:
        messages.error(request, _("Fill in the address the test should go to."))
        return
    if guesses.count(f"mail-test:{request.user.pk}") > 20:
        messages.error(request, _("That's a lot of tests. Try again in 15 minutes."))
        return
    try:
        mail.send(to, "test", languages.of(request.user))
    except mail.Unsent as error:
        messages.error(request, _("The test wasn't sent. %(error)s") % {"error": error})
    else:
        messages.success(
            request, _("The test for %(to)s is on its way. Look for it there, also under spam.") % {"to": to}
        )


def _save(request) -> None:
    client = request.POST.get("mail_google_id", "").strip()
    if not siteconfig.OPTIONS["mail_google_id"].pinned and client != siteconfig.get("mail_google_id"):
        google.disconnect()  # what Google gave only works with the client it was given to
    for group in GROUPS:
        save_rows(request, group)
    lacks = mail.missing()
    if not lacks:
        messages.success(request, _("Saved. Send yourself a test to see that it works."))
    elif lacks == ["mail_google_token"]:
        messages.success(request, _("Saved. Now connect the Google account."))
    else:
        messages.success(request, _("Settings saved."))


@never_cache
@admin_required
def google_start(request):
    """A link and not a form, since the page policy keeps forms on this site."""
    if not all(siteconfig.get(key) for key in google.CLIENT):
        messages.error(request, _("Save Google's client ID and secret first."))
        return redirect("mail")
    if not request.is_secure() and request.get_host().split(":")[0] not in ("localhost", "127.0.0.1"):
        messages.error(request, _("Google only sends you back to an https address. Open HoardStuff at one first."))
        return redirect("mail")
    try:
        return redirect(google.start(request))
    except ServiceError as error:
        messages.error(request, str(error))
        return redirect("mail")


@never_cache
@admin_required
def google_back(request):
    try:
        address = google.finish(request)
    except (openid.Refused, ServiceError) as error:
        messages.error(request, str(error))
        return redirect("mail")
    if not siteconfig.OPTIONS["mail_through"].pinned:
        siteconfig.save("mail_through", "google")
    messages.success(request, _("Email goes out through %(address)s now. Send yourself a test.") % {"address": address})
    return redirect("mail")


@admin_required
def edit(request):
    if request.method == "POST":
        if request.POST.get("action") == "test":
            _test(request)
        elif request.POST.get("action") == "disconnect":
            google.disconnect()
            messages.success(request, _("HoardStuff can no longer send from that Google account."))
        elif wrong := _wrong({key: value.strip() for key, value in request.POST.items()}):
            messages.error(request, wrong)
        else:
            _save(request)
        return redirect("mail")
    current = siteconfig.values()
    lacks = mail.missing(current)
    return render(
        request,
        "mail.html",
        {
            "how": rows("mail"),
            "google": rows("mail_google"),
            "server": rows("mail_server"),
            "can_connect": all(current[key] for key in google.CLIENT),
            "account": current["mail_google_address"],
            "bases": https.bases(request),
            "ready": not lacks,
            "no_address": "url" in lacks,
            "url": current["url"],
            "problem": mail.problem() if not lacks else "",
        },
    )
