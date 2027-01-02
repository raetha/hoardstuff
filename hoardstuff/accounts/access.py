import hashlib
import hmac
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _

from . import two_step
from .models import User

# Shows that someone gave the setup code. In a signed cookie and not in the session, which is in the database that
# may be about to change.
SETTING_UP, SALT, LASTS = "setup", "hoardstuff: setting up", 24 * 60 * 60


def admin_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapped


def confirm_and_redo(request, back: str):
    """Asks who it is instead of doing what a form asked for, and says that it wasn't done."""
    request.session["confirming"] = reverse(back)
    messages.warning(request, _("Nothing is changed yet. Do it again once you've shown that it's you."))
    return redirect("confirm")


def confirm_first(view=None, *, back: str = "account"):
    """For pages that change how someone signs in, or delete their account. A session lasts for weeks, so an
    open browser isn't proof enough: after a quarter of an hour they give their password or passkey again."""
    if view is None:
        return lambda view: confirm_first(view, back=back)

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not two_step.confirmed(request):
            # Back to the page itself afterwards. A form has to be sent again, so from there it is *back*.
            if request.method == "GET":
                request.session["confirming"] = request.get_full_path()
                return redirect("confirm")
            return confirm_and_redo(request, back)
        return view(request, *args, **kwargs)

    return wrapped


def setup_code() -> str:
    """What the first account needs. Only whoever can read the container's log knows it, so a stranger who finds
    a new server first can't take it. It comes from the secret key, so every worker process has the same one."""
    letters = "abcdefghjkmnpqrstuvwxyz23456789"  # without those that look alike
    digest = hmac.digest(settings.SECRET_KEY.encode(), b"hoardstuff: the first account", hashlib.sha256)
    code = "".join(letters[byte % len(letters)] for byte in digest[:12])
    return "-".join(code[i : i + 4] for i in range(0, 12, 4))


def is_setup_code(given: str) -> bool:
    """However it is typed: capitals, spaces and dashes don't matter."""
    plain = "".join(c for c in given.lower() if c.isalnum())
    return hmac.compare_digest(plain.encode(), setup_code().replace("-", "").encode())


def remember_code(answer) -> None:
    answer.set_signed_cookie(SETTING_UP, "open", salt=SALT, max_age=LASTS, httponly=True, samesite="Lax")


def gave_code(request) -> bool:
    return request.get_signed_cookie(SETTING_UP, default="", salt=SALT, max_age=LASTS) == "open"


def sets_up(request) -> bool:
    """Whether whoever asks may do what the steps on a new server do, which ends with the first account."""
    return gave_code(request) and not User.objects.exists()
