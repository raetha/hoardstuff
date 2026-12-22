from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse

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
