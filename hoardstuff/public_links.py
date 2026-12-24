"""Public links: an address with a token in it, that lets anyone look at a collection, a list or a wish list. What has
one keeps it in `public_token`, and is `public` while it is looked at that way."""

import secrets

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.translation import gettext as _

from hoardstuff import siteconfig


def allowed() -> bool:
    return siteconfig.enabled("public_links")


def opened(found, token: str):
    """The one of these with this token. Links don't work while the server allows none, or for an account that is
    turned off."""
    if not allowed():
        raise Http404
    one = get_object_or_404(found.filter(owner__is_active=True).select_related("owner"), public_token=token)
    one.public = True
    return one


def unlisted(response):
    """Asks search engines to leave it out."""
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def change(request, found) -> None:
    """Makes a link, or stops it for good: the next one is different."""
    make = "stop" not in request.POST
    if make and not allowed():
        raise PermissionDenied
    found.public_token = secrets.token_urlsafe(24) if make else ""
    found.save(update_fields=["public_token"])
    messages.success(
        request, _("Anyone with the link can look now.") if make else _("The public link has stopped working.")
    )


def shown(request, found, page: str) -> dict:
    """What _public_link.html needs. *page* is the name of the address it leads to."""
    link = found.public_token and request.build_absolute_uri(reverse(page, args=[found.public_token]))
    return {"public_allowed": allowed(), "public_link": link}
