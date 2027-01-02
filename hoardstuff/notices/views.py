from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff import mail

from .models import Kind, Muted


def choices(user) -> list[tuple]:
    """Each kind of email with what it says and whether they get it, for their account page. Nothing while this server
    can't send any."""
    if not mail.ready():
        return []
    muted = set(user.muted.values_list("kind", flat=True))
    return [(kind.value, kind.label, kind.value not in muted) for kind in Kind.for_(user)]


@require_POST
def choose(request):
    wanted = request.POST.getlist("emails")
    request.user.muted.filter(kind__in=wanted).delete()
    Muted.objects.bulk_create(
        [Muted(user=request.user, kind=kind) for kind in Kind.for_(request.user) if kind not in wanted],
        ignore_conflicts=True,
    )
    messages.success(request, _("Saved."))
    return redirect(f"{reverse('account')}#emails")
