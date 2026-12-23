import logging

from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse

from . import access, devices
from .models import User

log = logging.getLogger("hoardstuff.setup")


class FirstRunMiddleware:
    """Sends every page to the setup form until the first account exists."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.ready = self.told = False

    def __call__(self, request):
        if not self.ready:
            self.ready = User.objects.exists()
        if not self.ready and not self.told and not request.path.startswith(reverse("health")):
            self.told = True
            log.warning("The first account runs this server. The setup code for it is %s", access.setup_code())
        allowed = (reverse("setup"), reverse("health"), f"/{settings.STATIC_URL.strip('/')}/")
        if not self.ready and not request.path.startswith(allowed):
            return redirect("setup")
        return self.get_response(request)


class DeviceMiddleware:
    """Signs out a browser whose entry under "Where you're signed in" was ended."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and not devices.still_signed_in(request):
            logout(request)
        return self.get_response(request)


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
        if length > (self.KNOWN if request.user.is_authenticated else self.STRANGER):
            return HttpResponse("That is more than HoardStuff takes at once.", status=413, content_type="text/plain")
        return self.get_response(request)
