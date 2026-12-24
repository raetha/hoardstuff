"""Signing in at a service with a short code (OAuth 2.0 device authorization, RFC 8628).

HoardStuff shows a code and a link. The person enters the code at the service, signed in there, and says yes.
It suits servers at home: the service never has to reach this one, there is no address to register for each
server, and nobody copies a key or gives us a password."""

import logging
import secrets
import time
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, quote, urlencode

from django.utils.translation import gettext as _

from .web import ServiceError, SignInNeeded, send

log = logging.getLogger(__name__)
GRANT = "urn:ietf:params:oauth:grant-type:device_code"


@dataclass(frozen=True)
class DeviceSignIn:
    """Where a service does this, and as which app. The client id isn't a secret: every HoardStuff has it."""

    client_id: str
    start: str
    token: str
    scope: str = ""
    refresh: str = ""  # where tokens are renewed, when that is another address
    # For a service from before the standard: whether it wants JSON, what it calls the device code, and its headers.
    json: bool = False
    code_name: str = "device_code"
    headers: dict = field(default_factory=dict)


@dataclass(frozen=True)
class SecretSignIn:
    """OAuth 1.0a, for a service that never went further. The person says yes there and gets a code to bring back here,
    so this too works for a server that the service can't reach. It wants a secret of the app, which each server's
    owner gets for themselves: one of ours would be for all to read.

    What comes of it is a token and its secret with a space between them, which never expire."""

    client_id: str
    client_secret: str = field(repr=False)
    start: str
    approve: str
    token: str


def signed(client_id: str, client_secret: str, token: str = "", token_secret: str = "", **more) -> str:
    """The Authorization header of OAuth 1.0a. Over https the secrets themselves are the signature."""
    said = {
        "oauth_consumer_key": client_id, "oauth_nonce": secrets.token_hex(16),
        "oauth_signature": f"{quote(client_secret, safe='')}&{quote(token_secret, safe='')}",
        "oauth_signature_method": "PLAINTEXT", "oauth_timestamp": str(int(time.time())), "oauth_version": "1.0",
        **({"oauth_token": token} if token else {}), **more,
    }  # fmt: skip
    return "OAuth " + ", ".join(f'{name}="{quote(value, safe="")}"' for name, value in said.items())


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

    code: str  # what they enter there. Empty when they get one there, to enter here
    link: str  # where
    device_code: str = field(repr=False)
    interval: int = 5  # seconds to leave between asking whether they did
    expires_at: float = 0


def _post(name: str, signin: DeviceSignIn, url: str, form: dict):
    return send(name, url, headers=signin.headers, **{"json" if signin.json else "form": form})


def _reason(answer) -> str:
    """What a service says went wrong, for the log. Never the rest of an answer, which can hold tokens."""
    if not isinstance(answer, dict):
        return "no reason given"
    return " ".join(str(answer[key]) for key in ("error", "error_description", "message") if answer.get(key))[:200] or (
        "no reason given"
    )


def _form(answer) -> dict[str, str]:
    return dict(parse_qsl(answer)) if isinstance(answer, str) else {}


def _begin_with_secret(name: str, signin: SecretSignIn) -> Pending:
    headers = {
        "Authorization": signed(signin.client_id, signin.client_secret),
        "Content-Type": "application/x-www-form-urlencoded",
    }
    status, answer = send(name, signin.start, headers=headers, text=True)
    if status == 200:
        given = _form(answer)
        if not given.get("oauth_token") or not given.get("oauth_token_secret"):
            raise ServiceError(_("%(name)s sent something that can't be read.") % {"name": name})
        return Pending(
            code="",
            link=f"{signin.approve}?{urlencode({'oauth_token': given['oauth_token']})}",
            device_code=f"{given['oauth_token']} {given['oauth_token_secret']}",
            expires_at=time.time() + 15 * 60,
        )
    log.warning("%s didn't start a sign-in (%s, %s)", name, status, _reason(answer))
    if status in (400, 401, 403):
        raise ServiceError(
            _("%(name)s doesn't know this server. Its owner has to check the key and secret in Server settings.")
            % {"name": name}
        )
    raise ServiceError(_("%(name)s couldn't start signing in (%(status)s).") % {"name": name, "status": status})


def _finish_with_secret(name: str, signin: SecretSignIn, pending: Pending, code: str) -> Tokens:
    if not code:
        raise ServiceError(_("Enter the code that %(name)s shows you once you said yes.") % {"name": name})
    if time.time() > pending.expires_at:
        raise SignInNeeded(_("That took too long. Start again for a new code."))
    token, _space, secret = pending.device_code.partition(" ")
    headers = {
        "Authorization": signed(signin.client_id, signin.client_secret, token, secret, oauth_verifier=code),
        "Content-Type": "application/x-www-form-urlencoded",
    }
    status, answer = send(name, signin.token, headers=headers, method="POST", text=True)
    if status == 200:
        given = _form(answer)
        if not given.get("oauth_token") or not given.get("oauth_token_secret"):
            raise ServiceError(_("%(name)s sent something that can't be read.") % {"name": name})
        return Tokens(f"{given['oauth_token']} {given['oauth_token_secret']}")
    log.warning("%s didn't finish a sign-in (%s, %s)", name, status, _reason(answer))
    if status in (400, 401, 403):
        raise ServiceError(_("%(name)s doesn't take that code. Check it, or start again.") % {"name": name})
    raise ServiceError(_("%(name)s couldn't finish signing in (%(status)s).") % {"name": name, "status": status})


def begin(name: str, signin: DeviceSignIn | SecretSignIn) -> Pending:
    if isinstance(signin, SecretSignIn):
        return _begin_with_secret(name, signin)
    form = {"client_id": signin.client_id, **({"scope": signin.scope} if signin.scope else {})}
    status, answer = _post(name, signin, signin.start, form)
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
        log.warning("%s started a sign-in in a way that can't be read (%s)", name, type(exc).__name__)
        raise ServiceError(_("%(name)s sent something that can't be read.") % {"name": name}) from exc
    log.warning("%s didn't start a sign-in (%s, %s)", name, status, _reason(answer))
    raise ServiceError(_("%(name)s couldn't start signing in (%(status)s).") % {"name": name, "status": status})


def finish(name: str, signin: DeviceSignIn | SecretSignIn, pending: Pending, code: str = "") -> Tokens | None:
    """The tokens once the person has said yes, or None while they haven't. Raises SignInNeeded when they said
    no or took too long. Asking too fast makes pending.interval longer. *code* is what they got there, if anything."""
    if isinstance(signin, SecretSignIn):
        return _finish_with_secret(name, signin, pending, code)
    form = {"grant_type": GRANT, signin.code_name: pending.device_code, "client_id": signin.client_id}
    status, answer = _post(name, signin, signin.token, form)
    if status == 200:
        return _tokens(name, answer)
    log.info("%s: the code isn't good for signing in yet (%s, %s)", name, status, _reason(answer))
    # Trakt says it with the status alone.
    bare = {
        400: "authorization_pending", 404: "expired_token", 409: "expired_token", 410: "expired_token",
        418: "access_denied", 429: "slow_down",
    }.get(status)  # fmt: skip
    said = answer.get("error") or bare if isinstance(answer, dict) else bare
    if said == "authorization_pending" and pending.expires_at and time.time() > pending.expires_at:
        said = "expired_token"
    match said:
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
    status, answer = _post(name, signin, signin.refresh or signin.token, form)
    if status == 200:
        return _tokens(name, answer, tokens.refresh)
    if status in (400, 401) and isinstance(answer, dict) and answer.get("error") == "invalid_grant":
        raise SignInNeeded(_("%(name)s no longer lets HoardStuff in. Link your account again.") % {"name": name})
    log.warning("%s didn't renew a sign-in (%s, %s)", name, status, _reason(answer))
    raise ServiceError(_("%(name)s answered with an error (%(status)s).") % {"name": name, "status": status})


def _tokens(name: str, answer, refresh: str = "") -> Tokens:
    try:
        lasts = int(answer.get("expires_in") or 0)
        return Tokens(answer["access_token"], answer.get("refresh_token") or refresh, lasts and time.time() + lasts)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        log.warning("%s sent tokens that can't be read (%s)", name, type(exc).__name__)
        raise ServiceError(_("%(name)s sent something that can't be read.") % {"name": name}) from exc
