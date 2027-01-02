"""Lists and favorites as a feature that can be turned off: see hoardstuff/extras."""

from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from hoardstuff import public_links
from hoardstuff.extras import Extra
from hoardstuff.inventory import history
from hoardstuff.inventory.models import Action

from .models import ListEntry, ThingList


def _kept(person) -> list[str]:
    lists = ThingList.objects.filter(favorites=None).count()
    links = ThingList.objects.exclude(public_token="").count() if public_links.allowed() else 0
    hearts = ListEntry.objects.filter(list__favorites=True).count()
    return [
        text % {"total": total}
        for total, text in (
            (lists, ngettext("%(total)s list.", "%(total)s lists.", lists)),
            (links, ngettext("%(total)s has a public link.", "%(total)s have a public link.", links)),
            (
                hearts,
                ngettext("%(total)s thing is a favorite.", "%(total)s things are favorites.", hearts),
            ),
        )
        if total
    ]


def _clear() -> None:
    ThingList.objects.all().delete()
    history.forget_all(kinds=[Action.Kind.LISTS], beside=["lists"])


EXTRA = Extra(
    key="lists",
    name=_("Lists and favorites"),
    about=_("Put things from any collection together in a list, such as the best of the year, and share it."),
    when_off=_(
        "When it is off, lists and favorites don't show anywhere, and their public links stop working. Nothing is "
        "deleted, and the same links work again once it is on."
    ),
    is_off=_("Lists and favorites are turned off"),
    menu=_("Lists"),
    page="lists",
    pages=frozenset({"lists", "list", "list_settings"}),
    kept=_kept,
    clear=_clear,
)
