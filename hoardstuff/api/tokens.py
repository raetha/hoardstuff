"""The tokens that let programs in. One stands for a person: a program sees what they see, and changes what they may
change, unless the token is only for looking."""

import hashlib
import secrets
from datetime import timedelta

from django.contrib.auth.models import AnonymousUser
from django.db.models import Q
from django.utils import timezone

from hoardstuff.accounts import two_step

from .models import Grant, Token

START = "hoard_"  # so that people, and programs that look for lost secrets, know one when they see it
LONGEST = 200
NOTED_EVERY = timedelta(minutes=5)
MOST = 50  # for one person


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def make(request, name: str, *, changes: bool, ends_on=None) -> tuple[Token, str]:
    """A new token for whoever is signed in, and its text, which is shown once."""
    text = START + secrets.token_urlsafe(32)
    both_steps = two_step.both_steps_elsewhere(request)
    return Token.objects.create(
        user=request.user, name=name, digest=_digest(text), changes=changes, ends_on=ends_on, both_steps=both_steps
    ), text


def working():
    """Those that haven't run out."""
    now = Q(works_until=None) | Q(works_until__gt=timezone.now())
    return Token.objects.filter(now, Q(ends_on=None) | Q(ends_on__gte=timezone.localdate()))


def of(user):
    """What someone let in, without the apps that never came for their token."""
    return user.tokens.exclude(grant__used=False).select_related("grant")


def _sent(request) -> str:
    """The token in a request. Never in its address, which ends up in logs."""
    way, _space, text = request.headers.get("Authorization", "").partition(" ")
    return text.strip() if way.lower() == "bearer" else ""


def _opened(request) -> Token | None:
    text = _sent(request)
    if not text.startswith(START) or len(text) > LONGEST:
        return None
    return working().select_related("user", "grant").filter(digest=_digest(text), user__is_active=True).first()


def _note(request, token: Token) -> None:
    now = timezone.now()
    if token.last_used is None or now - token.last_used > NOTED_EVERY:
        # An update, not a save, which would bring back one that was removed a moment ago.
        said = {"last_used": now, "address": request.META.get("REMOTE_ADDR", "")[:45]}
        Token.objects.filter(pk=token.pk).update(**said)
    if (grant := getattr(token, "grant", None)) and not grant.arrived:
        Grant.objects.filter(pk=grant.pk).update(arrived=True)


def is_api(path: str) -> bool:
    return path.startswith("/api/")


class TokenMiddleware:
    """Says who a program is there for, before anything else asks. Being signed in in a browser counts for nothing
    here, so that no other site can have a browser ask in someone's name."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.token = None
        if is_api(request.path):
            request.token = _opened(request)
            request.user = request.token.user if request.token else AnonymousUser()
            if request.token:
                _note(request, request.token)
        return self.get_response(request)
