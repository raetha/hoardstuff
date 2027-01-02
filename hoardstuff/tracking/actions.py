"""What someone can note about a thing for themselves."""

from django.utils.translation import gettext as _

from hoardstuff.actions import Did, checked
from hoardstuff.inventory import history
from hoardstuff.inventory.access import open_item
from hoardstuff.inventory.models import Action

from .models import Personal


def of(user, item) -> Personal:
    """What this person makes of a thing. Not saved yet when they never said."""
    mine = Personal.objects.filter(user=user, item=item).first() or Personal(user=user, item=item)
    mine.item = item
    return mine


def note(person, pk: int, fill) -> Did:
    """Anyone who can see a thing may keep their own notes on it: that changes nothing for others. *fill* makes a
    PersonalForm for what they noted until now."""
    item = open_item(person, pk)
    with history.doing(person, Action.Kind.YOURS) as done:
        done.beside.watch_yours([item])
        checked(fill(of(person, item))).save()
    return Did(done, _("Saved. Only you see this."), item)
