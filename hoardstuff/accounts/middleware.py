from django.conf import settings
from django.contrib.auth import logout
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
    """Signs out a browser whose entry under "Where you're signed in" was ended."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and not devices.still_signed_in(request):
            logout(request)
        return self.get_response(request)
