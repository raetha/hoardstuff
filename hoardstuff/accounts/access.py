from functools import wraps

from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect

from . import two_step


def admin_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapped


def confirm_first(view):
    """For pages that change how someone signs in. A session lasts for weeks, so an open browser
    isn't proof enough: after a quarter of an hour they give their password or passkey again."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not two_step.confirmed(request):
            return redirect("confirm")
        return view(request, *args, **kwargs)

    return wrapped
