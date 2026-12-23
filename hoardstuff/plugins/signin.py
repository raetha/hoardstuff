"""Signing in at a service with a short code (OAuth 2.0 device authorization, RFC 8628).

HoardStuff shows a code and a link. The person enters the code at the service, signed in there, and says yes.
It suits servers at home: the service never has to reach this one, there is no address to register for each
server, and nobody copies a key or gives us a password."""

import time
from dataclasses import dataclass, field

from django.utils.translation import gettext as _

from .web import ServiceError, SignInNeeded, send

GRANT = "urn:ietf:params:oauth:grant-type:device_code"


@dataclass(frozen=True)
class DeviceSignIn:
    """Where a service does this, and as which app. The client id isn't a secret: every HoardStuff has it."""

    client_id: str
    start: str
    token: str
    scope: str = ""
    refresh: str = ""  # where tokens are renewed, when that is another address


@dataclass
class Tokens:
    access: str = field(repr=False)
    refresh: str = field(repr=False, default="")
    expires_at: float = 0  # 0 is never

    @property
    def old(self) -> bool:
        """Whether it is time for new ones: an hour early, so that a long sync doesn't stop halfway."""
        return bool(self.expires_at) and time.time() > self.expires_at - 3600


@dataclass
class Pending:
    """A sign-in that waits for the person."""

    code: str  # what they enter
    link: str  # where
    device_code: str = field(repr=False)
    interval: int = 5  # seconds to leave between asking whether they did
    expires_at: float = 0


def begin(name: str, signin: DeviceSignIn) -> Pending:
    form = {"client_id": signin.client_id, **({"scope": signin.scope} if signin.scope else {})}
    status, answer = send(name, signin.start, form=form)
    try:
        # Trakt has it from before the standard, and calls it a url.
        link = answer.get("verification_uri") or answer["verification_url"] if status == 200 else ""
        if link.startswith("https://"):
            return Pending(
                code=answer["user_code"],
                link=link,
                device_code=answer["device_code"],
                interval=max(int(answer.get("interval") or 5), 1),
                expires_at=time.time() + int(answer["expires_in"]),
            )
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ServiceError(_("%(name)s sent something that can't be read.") % {"name": name}) from exc
    raise ServiceError(_("%(name)s couldn't start signing in (%(status)s).") % {"name": name, "status": status})


def finish(name: str, signin: DeviceSignIn, pending: Pending) -> Tokens | None:
    """The tokens once the person has said yes, or None while they haven't. Raises SignInNeeded when they said
    no or took too long. Asking too fast makes pending.interval longer."""
    form = {"grant_type": GRANT, "device_code": pending.device_code, "client_id": signin.client_id}
    status, answer = send(name, signin.token, form=form)
    if status == 200:
        return _tokens(name, answer)
    # Trakt says it with the status alone.
    bare = {400: "authorization_pending", 410: "expired_token", 418: "access_denied", 429: "slow_down"}.get(status)
    match answer.get("error") or bare if isinstance(answer, dict) else bare:
        case "authorization_pending":
            return None
        case "slow_down":
            pending.interval += 5
            return None
        case "access_denied":
            raise SignInNeeded(_("You said no at %(name)s, so nothing is linked.") % {"name": name})
        case "expired_token":
            raise SignInNeeded(_("That code is too old. Start again for a new one."))
    raise ServiceError(_("%(name)s couldn't finish signing in (%(status)s).") % {"name": name, "status": status})


def renew(name: str, signin: DeviceSignIn, tokens: Tokens) -> Tokens:
    """New tokens for old ones. The old refresh token often works only once, so save these before anything else."""
    if not tokens.refresh:
        raise SignInNeeded(_("%(name)s no longer lets HoardStuff in. Link your account again.") % {"name": name})
    form = {"grant_type": "refresh_token", "refresh_token": tokens.refresh, "client_id": signin.client_id}
    status, answer = send(name, signin.refresh or signin.token, form=form)
    if status == 200:
        return _tokens(name, answer, tokens.refresh)
    if status in (400, 401) and isinstance(answer, dict) and answer.get("error") == "invalid_grant":
        raise SignInNeeded(_("%(name)s no longer lets HoardStuff in. Link your account again.") % {"name": name})
    raise ServiceError(_("%(name)s answered with an error (%(status)s).") % {"name": name, "status": status})


def _tokens(name: str, answer, refresh: str = "") -> Tokens:
    try:
        lasts = int(answer.get("expires_in") or 0)
        return Tokens(answer["access_token"], answer.get("refresh_token") or refresh, lasts and time.time() + lasts)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ServiceError(_("%(name)s sent something that can't be read.") % {"name": name}) from exc
