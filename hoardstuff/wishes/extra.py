"""Wish lists as a feature that can be turned off: see hoardstuff/extras."""

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext

from hoardstuff import public_links
from hoardstuff.extras import Extra
from hoardstuff.inventory import history
from hoardstuff.inventory.models import Action, OldPicture

from .models import Gift, WishList


def _kept(person) -> list[str]:
    """How many, never whose. Gifts on this person's own lists are left out, and that is said whether there are any or
    not: nobody may find out that something is marked for them."""
    lists = WishList.objects.count()
    links = WishList.objects.exclude(public_token="").count() if public_links.allowed() else 0
    gifts = Gift.objects.exclude(wish__list__owner=person).filter(wish__got_at=None, wish__dropped_at=None)
    gifts = gifts.filter(wish__list__gifts=True).count()
    found = [
        text % {"total": total}
        for total, text in (
            (lists, ngettext("%(total)s wish list.", "%(total)s wish lists.", lists)),
            (links, ngettext("%(total)s has a public link.", "%(total)s have a public link.", links)),
            (gifts, ngettext("%(total)s thing is marked as a gift.", "%(total)s things are marked as gifts.", gifts)),
        )
        if total
    ]
    if WishList.objects.filter(owner=person, gifts=True).exists():
        found.append(_("Gifts on your own wish lists aren't counted here, so that they stay a surprise."))
    return found


def _clear() -> None:
    """Also what someone removed and could still bring back. The pictures go with each wish."""
    WishList.objects.all().delete()
    OldPicture.objects.exclude(person=None).delete()
    history.forget_all(kinds=[Action.Kind.WISHES], beside=["wishes"])


EXTRA = Extra(
    key="wish-lists",
    name=gettext_lazy("Wish lists"),
    about=gettext_lazy("Lists of what people would like to have, to share with family or with a public link."),
    when_off=gettext_lazy(
        "When it is off, wish lists don't show anywhere, their public links stop working, and shops aren't asked for "
        "prices. People can't see what they marked as a gift either. Nothing is deleted unless you choose so, "
        "and the same links work again once it is on."
    ),
    is_off=gettext_lazy("Wish lists are turned off"),
    menu=gettext_lazy("Wishes"),
    page="wishes",
    pages=frozenset({"wishes", "wish_list", "wish_list_settings", "wish_add", "wish_edit", "wish_new", "wish_start"}),
    kept=_kept,
    clear=_clear,
)
