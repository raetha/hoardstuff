from django.shortcuts import redirect
from django.utils.dateparse import parse_date
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from hoardstuff.actions import Refused
from hoardstuff.asked import refused
from hoardstuff.inventory import history

from . import actions
from .actions import of
from .forms import PersonalForm


def shown(user, item) -> dict:
    """What a thing's page needs to show this person's side of it."""
    mine = of(user, item)
    reads = [{name: parse_date(day) for name, day in read.items()} for read in reversed(mine.reads)]
    ask = _("Say what you think of it")
    if mine.item.collection.type.has.progress:
        ask = _("Say how far you are, or what you think of it")
    return {"mine": mine, "reads": reads, "yours": PersonalForm(instance=mine), "yours_ask": ask}


@require_POST
def personal(request, pk):
    """Anyone who can see a thing may keep their own notes on it."""
    try:
        did = actions.note(request.user, pk, lambda mine: PersonalForm(request.POST, instance=mine))
    except Refused as no:
        refused(request, no.form)
    else:
        history.tell(request, did.says, did.done)
    return redirect("item", pk)
