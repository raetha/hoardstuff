from django.contrib import messages
from django.shortcuts import redirect
from django.utils.dateparse import parse_date
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff.inventory.views import _open_item

from .forms import PersonalForm
from .models import WORDS, Personal


def of(user, item) -> Personal:
    """What this person makes of a thing. Not saved yet when they never said."""
    mine = Personal.objects.filter(user=user, item=item).first() or Personal(user=user, item=item)
    mine.item = item
    return mine


def shown(user, item) -> dict:
    """What a thing's page needs to show this person's side of it."""
    mine = of(user, item)
    reads = [{name: parse_date(day) for name, day in read.items()} for read in reversed(mine.reads)]
    ask = _("Say what you think of it")
    if mine.item.collection.type.lookup in WORDS:
        ask = _("Say how far you are, or what you think of it")
    return {"mine": mine, "reads": reads, "yours": PersonalForm(instance=mine), "yours_ask": ask}


@require_POST
def personal(request, pk):
    """Anyone who can see a thing may keep their own notes on it: that changes nothing for others."""
    item = _open_item(request.user, pk)
    form = PersonalForm(request.POST, instance=of(request.user, item))
    if form.is_valid():
        form.save()
        messages.success(request, _("Saved. Only you see this."))
    else:
        messages.error(request, " ".join(text for errors in form.errors.values() for text in errors))
    return redirect("item", pk)
