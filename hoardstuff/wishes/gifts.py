"""What others mean to give from a wish list.

The list's owner must not find out what is marked, or that anything is. So gifts are only read here and counted in
extra.py, and everything here turns the owner away, also from the public page. Someone without an account is known by
the *keys* that their browser's session has of what they marked."""

import secrets

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils.translation import gettext as _

from hoardstuff.actions import Did, Refused
from hoardstuff.lists.keeping import tidy

from .models import Gift, Wish, WishList


def shows_to(found: WishList, user) -> bool:
    """Whether they see what is marked, and can mark something."""
    return found.gifts and found.owner_id != user.pk


def _is_mine(user, keys):
    return lambda gift: bool(user.pk and gift.person_id == user.pk or gift.key and gift.key in keys)


def tell(found: WishList, user, wishes, keys=()) -> None:
    """Says of each thing how many of it are taken, by whom, and whether by whoever looks. Nothing to its owner."""
    if not shows_to(found, user):
        return
    marked = {}
    for gift in Gift.objects.filter(wish__in=wishes).select_related("person"):
        marked.setdefault(gift.wish_id, []).append(gift)
    mine = _is_mine(user, keys)
    for wish in wishes:
        gifts = marked.get(wish.pk, [])
        wish.taken, wish.left = len(gifts), max(0, wish.count - len(gifts))
        wish.yours = sum(map(mine, gifts))
        names = [str(gift.person) if gift.person else gift.name for gift in gifts if not mine(gift)]
        wish.givers = ", ".join(dict.fromkeys(filter(None, names)))


@transaction.atomic
def give(found: WishList, wish: Wish, user, *, name: str = "") -> Did:
    """Marks a thing as someone's gift, which comes back beside it. *name* is for who has no account."""
    if not shows_to(found, user):
        raise PermissionDenied
    wish = Wish.objects.select_for_update().get(pk=wish.pk)  # so that two people can't both give the last one
    if wish.got_at or wish.gifts.count() >= wish.count:
        raise Refused(_("Someone was before you with %(wish)s.") % {"wish": wish})
    if user.is_authenticated:
        gift = Gift.objects.create(wish=wish, person=user)
    else:
        gift = Gift.objects.create(wish=wish, key=secrets.token_hex(16), name=tidy(name))
    says = _("%(wish)s is marked as your gift. %(owner)s doesn't see that.") % {"wish": wish, "owner": found.owner}
    return Did(None, says, wish, gift)


def take_back(found: WishList, wish: Wish, user, keys=()) -> Did | None:
    """One of what they marked, or nothing when they marked none."""
    if not shows_to(found, user):
        raise PermissionDenied
    mine = [gift for gift in wish.gifts.all() if _is_mine(user, keys)(gift)]
    if not mine:
        return None
    mine[-1].delete()
    return Did(None, _("%(wish)s is free for someone else to give.") % {"wish": wish}, wish)
