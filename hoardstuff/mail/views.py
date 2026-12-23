from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _

from hoardstuff import languages, mail, siteconfig
from hoardstuff.accounts import guesses
from hoardstuff.accounts.access import admin_required
from hoardstuff.siteconfig.views import rows, save_rows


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
            request, _("The mail server took the test for %(to)s. Look for it there, also under spam.") % {"to": to}
        )


@admin_required
def edit(request):
    if request.method == "POST":
        if request.POST.get("action") == "test":
            _test(request)
        elif wrong := _wrong({key: value.strip() for key, value in request.POST.items()}):
            messages.error(request, wrong)
        else:
            save_rows(request, "mail")
            messages.success(request, _("Saved. Send yourself a test to see that it works."))
        return redirect("mail")
    current = siteconfig.values()
    lacks = mail.missing(current)
    return render(
        request,
        "mail.html",
        {
            "rows": rows("mail"),
            "ready": not lacks,
            "no_address": "url" in lacks,
            "url": current["url"],
            "problem": mail.problem() if not lacks else "",
        },
    )
