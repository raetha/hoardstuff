"""Letting in an app that someone signs in to, with OAuth 2.0 as RFC 9700 and RFC 8252 advise. The app opens a page of
HoardStuff in a browser, where signing in works as always, and never sees a password. What it gets in the end is a
Token like those that people make by hand, which lasts an hour and is replaced each time.

Every server is somewhere else, so no app can be known here beforehand. Instead it says what it is called and where its
answers go (RFC 7591), and its client_id is just that, signed: nothing is kept for an app that nobody lets in. Nothing
proves that an app is what it says, here or anywhere, so the page that asks says where the answer goes."""

import base64
import hashlib
import hmac
import ipaddress
import re
import secrets
from dataclasses import dataclass
from datetime import timedelta
from urllib.parse import urlencode, urlsplit, urlunsplit

from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from hoardstuff import jobs
from hoardstuff.accounts import two_step

from .models import Grant, Token
from .tokens import START, _digest

SALT = "hoardstuff.api.oauth"
LONGEST = 500  # letters of an address
MOST_ADDRESSES = 5
CODE_FOR = timedelta(minutes=5)
TOKEN_FOR = timedelta(hours=1)
UNUSED_FOR = timedelta(days=180)  # an app that nobody opened for this long has to ask again
LOOK, CHANGE = "read", "change"
OWN_SCHEME = re.compile(r"[a-z][a-z0-9-]*(\.[a-z0-9-]+)+")  # com.example.app, which has to have a dot


class Wrong(Exception):  # noqa: N818 - it says what an app got wrong
    """*code* is one of OAuth's, and *about* is for whoever writes the app."""

    def __init__(self, code: str, about: str):
        super().__init__(about)
        self.code, self.about = code, about


# ---- apps


@dataclass(frozen=True)
class App:
    name: str
    addresses: list[str]


def _is_this_machine(host: str | None) -> bool:
    try:
        return host == "localhost" or ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def is_address(text) -> bool:
    """Whether an answer may go there: to a website over https, to a program on the same machine, or to an app that
    the phone opens for it."""
    if not isinstance(text, str) or len(text) > LONGEST or not re.fullmatch(r"[!-~]+", text) or "#" in text:
        return False
    try:
        parts = urlsplit(text)
        parts.port  # noqa: B018, which raises for one that is no number
    except ValueError:
        return False
    if "@" in parts.netloc or "\\" in text:
        return False
    if parts.scheme == "https":
        return bool(parts.hostname)
    if parts.scheme == "http":
        return _is_this_machine(parts.hostname)
    return bool(OWN_SCHEME.fullmatch(parts.scheme))


def register(told) -> tuple[str, App]:
    """The client_id of an app that says what it is."""
    told = told if isinstance(told, dict) else {}
    addresses = told.get("redirect_uris")
    if not isinstance(addresses, list) or not 1 <= len(addresses) <= MOST_ADDRESSES:
        raise Wrong("invalid_redirect_uri", f"Send 1 to {MOST_ADDRESSES} redirect_uris.")
    if not all(map(is_address, addresses)):
        raise Wrong("invalid_redirect_uri", "Use https, http on 127.0.0.1, or a scheme such as com.example.app.")
    name = told.get("client_name")
    name = "".join(one for one in name if one.isprintable()).strip() if isinstance(name, str) else ""
    if not name:
        raise Wrong("invalid_client_metadata", "Send a client_name, which people see.")
    app = App(name[: Token.LONGEST], addresses)
    return signing.dumps([app.name, app.addresses], salt=SALT, compress=True), app


def app_of(client_id: str) -> App | None:
    try:
        return App(*signing.loads(client_id, salt=SALT)) if len(client_id) < 5000 else None
    except signing.BadSignature:
        return None


def goes_to(app: App, address: str) -> bool:
    """Whether the app said so. On the same machine the port can be another one each time."""
    if address in app.addresses:
        return True
    if not is_address(address) or urlsplit(address).scheme != "http":
        return False
    return any(_without_port(address) == _without_port(one) for one in app.addresses if one.startswith("http:"))


def _without_port(address: str) -> tuple:
    parts = urlsplit(address)
    return parts.scheme, parts.hostname, parts.path, parts.query


# ---- what it asks


@dataclass(frozen=True)
class Asking:
    """What an app asks of someone, once all of it is right."""

    app: App
    client_id: str
    address: str
    state: str
    challenge: str
    changes: bool

    def back(self, issuer: str, **said) -> str:
        """The address that the browser goes to with the answer."""
        return back(self.address, self.state, issuer, **said)

    @property
    def where(self) -> str:
        """Where that is, for people. Empty for a program on the same machine."""
        parts = urlsplit(self.address)
        return "" if parts.scheme == "http" else parts.netloc if parts.scheme == "https" else parts.scheme


def back(address: str, state: str, issuer: str, **said) -> str:
    parts = urlsplit(address)
    told = said | ({"state": state} if state else {}) | {"iss": issuer}
    return urlunsplit(parts._replace(query="&".join(filter(None, (parts.query, urlencode(told))))))


def read(asked) -> Asking:
    """Raises Wrong for what the app itself should hear. The caller made sure that the app and the address fit."""
    client_id, address = asked["client_id"], asked["redirect_uri"]
    if asked.get("response_type") != "code":
        raise Wrong("unsupported_response_type", "Only code works here.")
    challenge = asked.get("code_challenge", "")
    if asked.get("code_challenge_method") != "S256" or not re.fullmatch(r"[A-Za-z0-9_-]{43}", challenge):
        raise Wrong("invalid_request", "Send a code_challenge, with S256 as its method.")
    changes = CHANGE in asked.get("scope", "").split()
    return Asking(app_of(client_id), client_id, address, asked.get("state", ""), challenge, changes)


# ---- giving


def allow(request, asking: Asking, *, changes: bool) -> str:
    """Lets the app in as whoever is signed in, and returns the code that it trades for its token."""
    code = secrets.token_urlsafe(32)
    with transaction.atomic():
        token = Token.objects.create(
            user=request.user, name=asking.app.name, digest=_digest(secrets.token_urlsafe(32)),
            works_until=timezone.now(),
            changes=changes and asking.changes, both_steps=two_step.both_steps_elsewhere(request),
            ends_on=timezone.localdate() + UNUSED_FOR,
        )  # fmt: skip
        Grant.objects.create(
            token=token, app=_digest(asking.client_id), there=_digest(asking.address), challenge=asking.challenge,
            code=_digest(code),
        )  # fmt: skip
    return code


def _fresh(grant: Grant) -> dict:
    """A new token for an hour, and what gets the next one. The one before stops at once."""
    now, token = timezone.now(), grant.token
    access, refresh = (START + secrets.token_urlsafe(32) for _ in range(2))
    token.digest, token.works_until = _digest(access), now + TOKEN_FOR
    token.ends_on = timezone.localdate() + UNUSED_FOR
    grant.refresh, grant.arrived = _digest(refresh), False
    token.save()
    grant.save()
    return {
        "access_token": access, "token_type": "Bearer", "expires_in": int(TOKEN_FOR.total_seconds()),
        "refresh_token": refresh, "scope": f"{LOOK} {CHANGE}" if token.changes else LOOK,
    }  # fmt: skip


def _held(**which) -> Grant | None:
    """With its token, and nobody else can use it meanwhile."""
    found = Grant.objects.select_for_update().filter(**which).first()
    return found if found and found.token.user.is_active else None


NO_GRANT = "This doesn't work, or not any more. Ask the person again."


def trade(client_id: str, code: str, address: str, verifier: str) -> dict:
    """The first token for a code, which works once. Whoever brings one a second time may have stolen it, and it can't
    be told which of the two did, so then the token goes too."""
    with transaction.atomic():
        grant = _held(code=_digest(code))
        proof = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        fits = (
            grant
            and not grant.used
            and grant.token.created_at > timezone.now() - CODE_FOR
            and (grant.app, grant.there) == (_digest(client_id), _digest(address))
            and re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier)
            and hmac.compare_digest(proof, grant.challenge)
        )
        if fits:
            grant.used = True
            return _fresh(grant)
        if grant:
            grant.token.delete()
    raise Wrong("invalid_grant", NO_GRANT)


def renew(client_id: str, refresh: str) -> dict:
    """The next token. A refresh token works once. When the answer got lost on the way, the app has to bring the same
    one again: that works until it has used what it got. After that, someone else has a copy, and nobody gets in."""
    digest = _digest(refresh)
    with transaction.atomic():
        grant = _held(refresh=digest) or _held(before=digest)
        fits = (
            grant
            and grant.app == _digest(client_id)
            and grant.token.ends_on >= timezone.localdate()
            and (grant.refresh == digest or not grant.arrived)
        )
        if fits:
            grant.before = digest
            return _fresh(grant)
        if grant:
            grant.token.delete()
    raise Wrong("invalid_grant", NO_GRANT)


def revoke(text: str) -> None:
    """Someone signed out of the app."""
    digest = _digest(text)
    Token.objects.filter(Q(digest=digest) | Q(grant__refresh=digest), grant__isnull=False).delete()


@jobs.every(minutes=60)
def forget_apps() -> None:
    """The codes that nobody came for, and the apps that nobody used any more."""
    late = Q(grant__used=False, created_at__lt=timezone.now() - CODE_FOR)
    Token.objects.filter(late | Q(grant__used=True, ends_on__lt=timezone.localdate())).delete()
