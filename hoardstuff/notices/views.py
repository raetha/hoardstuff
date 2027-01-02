from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff import extras, mail

from .models import OF_LOANS, Kind, Muted


def _offered(user) -> list[Kind]:
    """Without those about a feature that is turned off, and those for administrators. What someone chose for them
    stays."""
    without = () if extras.is_on("loans") else OF_LOANS
    return [kind for kind in Kind if kind not in without and (kind != Kind.WANTED or user.is_staff)]


def choices(user) -> list[tuple]:
    """Each kind of email with what it says and whether they get it, for their account page. Nothing while this server
    can't send any."""
    if not mail.ready():
        return []
    muted = set(user.muted.values_list("kind", flat=True))
    return [(kind.value, kind.label, kind.value not in muted) for kind in _offered(user)]


@require_POST
def choose(request):
    wanted = request.POST.getlist("emails")
    request.user.muted.filter(kind__in=wanted).delete()
    Muted.objects.bulk_create(
        [Muted(user=request.user, kind=kind) for kind in _offered(request.user) if kind not in wanted],
        ignore_conflicts=True,
    )
    messages.success(request, _("Saved."))
    return redirect(f"{reverse('account')}#emails")
