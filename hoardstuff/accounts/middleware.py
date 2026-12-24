from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _

from hoardstuff.importing import receiving

from . import devices, two_step
from .models import User


class FirstRunMiddleware:
    """Sends every page to the setup form until the first account exists."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.ready = False

    def __call__(self, request):
        if not self.ready:
            self.ready = User.objects.exists()
        allowed = (reverse("setup"), reverse("health"), "/words/", f"/{settings.STATIC_URL.strip('/')}/")
        if not self.ready and not request.path.startswith(allowed):
            return redirect("setup")
        return self.get_response(request)


class DeviceMiddleware:
    """Signs out a browser whose entry under "Where you're signed in" was ended.

    However someone is signed out, their browser is told to forget what it kept of theirs: the offline copy."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        before = request.user.is_authenticated
        if before and not devices.still_signed_in(request):
            logout(request)
        response = self.get_response(request)
        if before and not request.user.is_authenticated:
            response["Clear-Site-Data"] = '"storage"'
        return response


class TwoStepMiddleware:
    """Keeps someone who has to use two-step sign-in, and doesn't yet, on the pages where they set it up."""

    OPEN = {
        "two_step_needed", "authenticator", "passkey_new", "passkey_new_options", "passkey_use", "passkey_options",
        "recovery_codes", "confirm", "logout", "account_delete",
    }  # fmt: skip

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        for_anyone = not getattr(view, "login_required", True)
        if for_anyone or not request.user.is_authenticated or request.resolver_match.url_name in self.OPEN:
            return None
        return redirect("two_step_needed") if two_step.must_add(request) else None


class AddressMiddleware:
    """Asks someone who has no email address here for one, before they go on. A form they had open already is still
    taken, so that nothing they typed is lost."""

    OPEN = TwoStepMiddleware.OPEN | {"address_needed", "account_email"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        for_anyone = not getattr(view, "login_required", True)
        if for_anyone or not request.user.is_authenticated or request.resolver_match.url_name in self.OPEN:
            return None
        if request.user.has_address or request.method not in ("GET", "HEAD"):
            return None
        return redirect_to_login(request.get_full_path(), reverse("address_needed"))


class BodyLimitMiddleware:
    """Refuses to take in more than a page here can use. Without it a stranger could fill the server's memory
    by sending the sign-in page something huge, since Django puts whatever comes aside before asking who sent it."""

    STRANGER = 1024 * 1024
    KNOWN = 210 * 1024 * 1024  # an import, which has a limit of its own just below this

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0  # Django then reads nothing
        most = self.KNOWN if request.user.is_authenticated else self.STRANGER
        if most == self.KNOWN and request.path == reverse("bring_back"):
            most = receiving.MOST
            # Before anything reads the form: that much doesn't fit where other uploads wait, which is in memory.
            request.upload_handlers = [receiving.OnDisk(request)]
        if length > most:
            return HttpResponse(_("That is more than HoardStuff takes at once."), status=413, content_type="text/plain")
        return self.get_response(request)
