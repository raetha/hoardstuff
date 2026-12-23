from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse

from . import devices
from .models import User


class FirstRunMiddleware:
    """Sends every page to the setup form until the first account exists."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.ready = False

    def __call__(self, request):
        if not self.ready:
            self.ready = User.objects.exists()
        allowed = (reverse("setup"), reverse("health"), f"/{settings.STATIC_URL.strip('/')}/")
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
