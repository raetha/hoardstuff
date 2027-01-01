"""People's email addresses, and the links that are sent to them.

`User.email` is confirmed, and only one person can have it. `User.new_email` was only typed. Each kind of link has
a token of its own that stops working once it was used, or once the address changes. "Email" in
docs/architecture.md has the reasons."""

import logging
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.tokens import PasswordResetTokenGenerator, default_token_generator
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.functional import lazy
from django.utils.http import base36_to_int, urlsafe_base64_encode
from django.utils.translation import gettext as _

from hoardstuff import clock, languages, mail

from . import devices, guesses
from .models import User

log = logging.getLogger("hoardstuff.signing_in")

RESETS = 3  # emails with a new password's link that anyone can cause for one person in a quarter of an hour
CONFIRMATIONS = 5  # emails one person can send to addresses they typed, in the same time


class _Link(PasswordResetTokenGenerator):
    """Good for the account and its addresses as they are now, for as long as *lasts*."""

    def __init__(self, purpose: str, lasts: timedelta):
        super().__init__()
        self.key_salt = f"hoardstuff.accounts.{purpose}"
        self.lasts = lasts

    def _make_hash_value(self, user, timestamp):
        return f"{super()._make_hash_value(user, timestamp)}|{user.new_email}"

    def check_token(self, user, token):
        if not super().check_token(user, token):
            return False
        age = self._num_seconds(self._now()) - base36_to_int(token.split("-")[0])
        return age <= self.lasts.total_seconds()


class _Confirm(_Link):
    def _make_hash_value(self, user, timestamp):
        """Without the last sign-in, since opening this link can take one."""
        return f"{user.pk}|{timestamp}|{user.email}|{user.new_email}"


RESET = _Link("reset", timedelta(hours=1))  # asked for by anyone, so not for long
INVITE = _Link("invite", timedelta(days=3))  # from someone who runs the server
CONFIRM = _Confirm("confirm", timedelta(days=3))
SHOWN = default_token_generator  # what the People page shows, to pass on by hand


def opens(user, token: str) -> bool:
    """Whether a link lets someone choose this account's password."""
    return any(kind.check_token(user, token) for kind in (SHOWN, INVITE, RESET))


def _password_link(user, kind) -> str:
    return mail.link("welcome", urlsafe_base64_encode(str(user.pk).encode()), kind.make_token(user))


def confirm(user, address: str) -> bool:
    """Makes an address theirs, once it is certain that they get what is sent there. False if someone else here
    has it. Only tell that to someone who has shown that they get its email."""
    address = User.objects.normalize_email(address)
    if address is None:
        return False
    try:
        with transaction.atomic():
            User.objects.filter(pk=user.pk).update(email=address, new_email="")
    except IntegrityError:
        return False
    user.email, user.new_email = address, ""
    return True


def offer(user, address: str) -> None:
    """Uses an address that another service says is theirs, for someone who has none here yet."""
    if not user.email and user.new_email in ("", User.objects.normalize_email(address)):
        confirm(user, address)


def used(user, token: str) -> str:
    """The address that opening an invitation proves, or nothing. Call it before the password changes."""
    return user.new_email if user.invited and not user.email and INVITE.check_token(user, token) else ""


def find(given: str) -> User | None:
    """Who signs in with this username or address. A confirmed address goes first, so that nobody can take
    someone's place by choosing their address as a username."""
    given = given.strip().lower()
    if not given:
        return None
    return User.objects.filter(email=given).first() or User.objects.filter(username=given).first()


# ---- what is sent


def ask(user) -> None:
    """Sends the link that confirms a new address. Raises mail.Unsent, also if there were too many already."""
    if guesses.count(f"confirm-address:{user.pk}") > CONFIRMATIONS:
        raise mail.Unsent(_("That's a lot of emails. Try again in 15 minutes."))
    link = mail.link("email_confirm", CONFIRM.make_token(user))
    # Without their name: anyone can make up both that and the address, and send strangers a message that way.
    mail.send(user.new_email, "confirm", languages.of(user), link=link)


def ask_and_say(request, user) -> None:
    """The same, and tells whoever waits for the page whether it went."""
    try:
        ask(user)
    except mail.Unsent as unsent:
        messages.error(
            request,
            _("No email was sent to %(person)s. %(error)s") % {"person": user.new_email, "error": unsent},
        )
    else:
        messages.success(
            request,
            _("We sent a link to %(new_email)s. Open it to confirm that address.") % {"new_email": user.new_email},
        )


def invite(user, *, named: bool = True) -> str:
    """Sends a link to choose a password, on behalf of someone who runs the server or looks after them, and says where
    it went. Not *named*, it has nothing that anybody typed. Raises mail.Unsent."""
    to = user.reachable_at
    template = "invite" if user.invited else "password"
    mail.send(to, template, person=user, named=named, link=_password_link(user, INVITE))
    return to


def recover(given: str, address: str) -> None:
    """Someone at *address* says they forgot their password. The page never tells them what happens here."""
    user = find(given)
    if user is None or not user.is_active:
        log.info("Someone at %s asked for a new password for %r, who isn't here", address, given[:150])
    elif not user.email:
        log.info("%r asked for a new password from %s, but has no confirmed address", user.username, address)
    elif guesses.count(f"reset:{user.pk}") > RESETS:
        log.warning("Too many requests for a new password for %r, the last from %s", user.username, address)
    else:
        log.info("%r asked for a new password from %s", user.username, address)
        mail.send(user.email, "forgot", person=user, link=_password_link(user, RESET))


def tell(request, user, what: str, to: str | None = None, **values) -> None:
    """Lets someone know that how they sign in was changed, in case it wasn't them. *what* is from gettext_lazy, with
    the *values* that go in it, since the email is in their language and not that of whoever is here."""
    to = to or user.email
    if to and mail.ready():
        browser = request.META.get("HTTP_USER_AGENT", "")
        mail.later(
            mail.send,
            to,
            "changed",
            person=user,
            what=lazy(lambda: str(what) % values if values else str(what), str)(),
            when=lazy(clock.moment, str)(timezone.now(), user),
            by=None if request.user == user or not request.user.is_authenticated else str(request.user),
            device=lazy(devices.describe, str)(browser),
            address=request.META.get("REMOTE_ADDR", ""),
        )
