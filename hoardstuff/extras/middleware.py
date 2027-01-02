from django.http import Http404
from django.shortcuts import render

from . import every, is_on, of_view


class ExtrasMiddleware:
    """Closes the pages of a feature that is off. A public link says no more than that there is nothing."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view, args, kwargs):
        if not (key := of_view(view)) or is_on(key):
            return None
        if not getattr(view, "login_required", True) or not request.user.is_authenticated:
            raise Http404
        return render(request, "extra_off.html", {"extra": every()[key]}, status=404)
