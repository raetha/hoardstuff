"""Makes something once, also for a program that asks twice: a phone that lost its connection can't tell whether what it
sent came through. It sends the same Idempotency-Key again, and gets the same answer.

The key is saved together with what was made, so there is never one without the other. Nothing is kept of a request that
went wrong, since asking again may then work."""

import hashlib
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from hoardstuff import jobs
from hoardstuff.inventory.history import AT_A_TIME

from .models import Answered

KEPT_FOR = timedelta(days=30)
HEADER = "Idempotency-Key"


class BadKey(ValueError):
    """Says why a key can't be used."""


def _digest(request) -> str:
    found = hashlib.sha256(f"{request.method} {request.path}\n".encode())
    if request.content_type != "multipart/form-data":
        found.update(request.body)
        return found.hexdigest()
    for name, values in sorted(request.POST.lists()):
        found.update(repr((name, values)).encode())
    for name, files in sorted(request.FILES.lists()):
        for one in files:
            found.update(repr((name, one.size)).encode())
            for some in one.chunks():
                found.update(some)
            one.seek(0)
    return found.hexdigest()


def once(request, work) -> tuple[int, dict | None]:
    """What *work* gives, its status and its answer, or what it gave before."""
    key = request.headers.get(HEADER, "")
    if not key or request.method != "POST":
        return work()
    if len(key) > Answered.LONGEST or not key.isascii() or not key.isprintable():
        raise BadKey(_("Send up to %(most)s plain letters and numbers.") % {"most": Answered.LONGEST})
    digest = _digest(request)
    with transaction.atomic():
        try:
            with transaction.atomic():
                row = Answered.objects.create(token=request.token, key=key, digest=digest)
        except IntegrityError:
            # Held, since otherwise MariaDB doesn't see what was saved while this waited.
            row = Answered.objects.select_for_update().get(token=request.token, key=key)
            if row.digest != digest:
                raise BadKey(_("This key was used for something else.")) from None
            return row.status, row.answer
        row.status, row.answer = work()
        row.save()
    return row.status, row.answer


@jobs.every(minutes=60)
def forget_answers() -> None:
    old = Answered.objects.filter(at__lt=timezone.now() - KEPT_FOR).order_by()
    while some := list(old.values_list("pk", flat=True)[:AT_A_TIME]):
        Answered.objects.filter(pk__in=some).delete()
