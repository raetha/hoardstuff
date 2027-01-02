from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _

from hoardstuff.backups import asking, restoring
from hoardstuff.importing import receiving

from . import access, devices, two_step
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
        if not self.ready and request.path.startswith("/api/"):
            return JsonResponse({"status": 503, "code": "not_set_up"}, status=503)
        if not self.ready and not request.path.startswith(allowed):
            return redirect("setup")
        return self.get_response(request)


class DeviceMiddleware:
    """Signs out a browser whose entry under "Where you're signed in" was ended.

    However someone is signed out, their browser is told to forget what it kept of theirs: the offline copy."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(request, "token", None):  # a program, which isn't signed in in any browser
            return self.get_response(request)
        before = request.user.is_authenticated
        if before and not devices.still_signed_in(request):
            logout(request)
        response = self.get_response(request)
        if before and not request.user.is_authenticated:
            response["Clear-Site-Data"] = '"storage"'
        return response


class SignedInMiddleware(LoginRequiredMiddleware):
    """Asks whoever isn't signed in to do that. What a form sent is lost by then, so it says so, and leads back to
    the page the form was on: many addresses that take a form have no page of their own."""

    def handle_no_permission(self, request, view_func):
        if request.method in ("GET", "HEAD"):
            return super().handle_no_permission(request, view_func)
        messages.warning(request, _("You were signed out, so nothing is changed. Sign in and do it again."))
        came_from = request.META.get("HTTP_REFERER", "")
        back = urlsplit(came_from)._replace(scheme="", netloc="", fragment="").geturl()
        if not (
            url_has_allowed_host_and_scheme(came_from, {request.get_host()})
            and url_has_allowed_host_and_scheme(back, None)
        ):
            back = reverse("home")
        return redirect_to_login(back)


class FirstThisMiddleware:
    """Sends someone who is signed in to a page where they have something to do first. Those in OPEN stay open."""

    OPEN: set[str] = set()

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        for_anyone = not getattr(view, "login_required", True)
        if for_anyone or not request.user.is_authenticated or request.resolver_match.url_name in self.OPEN:
            return None
        return self.elsewhere(request)

    def elsewhere(self, request):
        raise NotImplementedError


class TwoStepMiddleware(FirstThisMiddleware):
    """Keeps someone who has to use two-step sign-in, and doesn't yet, on the pages where they set it up."""

    OPEN = {
        "two_step_needed", "authenticator", "passkey_new", "passkey_new_options", "passkey_use", "passkey_options",
        "recovery_codes", "confirm", "logout", "account_delete",
    }  # fmt: skip

    def elsewhere(self, request):
        return redirect("two_step_needed") if two_step.must_add(request) else None


class AddressMiddleware(FirstThisMiddleware):
    """Asks someone who has no email address here for one, before they go on. A form they had open already is still
    taken, so that nothing they typed is lost."""

    OPEN = TwoStepMiddleware.OPEN | {"address_needed", "account_email"}

    def elsewhere(self, request):
        if request.user.has_address or request.method not in ("GET", "HEAD"):
            return None
        return redirect_to_login(request.get_full_path(), reverse("address_needed"))


class PlainTextMiddleware:
    """Refuses a text with a NUL in it, in the address or a form. No browser sends one by itself, and PostgreSQL can't
    keep or look for it, so anyone could otherwise get an error page anywhere."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):  # after the one for CSRF, which reads the form
        sent = (text for form in (request.GET, request.POST) for name, texts in form.lists() for text in (name, *texts))
        if "\0" in request.path or any("\0" in text for text in sent):
            return HttpResponse(_("That can't be read."), status=400, content_type="text/plain")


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
        runs_it = request.path == reverse("backup_send") and request.user.is_staff
        if runs_it or (request.path == reverse("setup_backup_send") and access.sets_up(request)):
            # Asked before it comes in, since that can take longer than a confirmation lasts.
            if not runs_it or two_step.confirmed(request):
                most, request.may_send_backup = asking.MOST_SENT, True
                where = {"where": settings.DATA_DIR, "prefix": f"{restoring.SENT}-"}
                request.upload_handlers = [receiving.OnDisk(request, **where)]
            elif length > self.STRANGER:
                late = _("You signed in a while ago. Go back, load the page again and show that it's you first.")
                return HttpResponse(late, status=413, content_type="text/plain")
        if length > most:
            return HttpResponse(_("That is more than HoardStuff takes at once."), status=413, content_type="text/plain")
        return self.get_response(request)
