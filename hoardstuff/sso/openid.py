"""OpenID Connect, as the side that asks: the authorization code flow with PKCE, a state and a nonce.

The browser only carries a code. What says who someone is comes straight from the service, signed by it."""

import base64
import hashlib
import hmac
import logging
import os
import secrets
import time
from dataclasses import dataclass
from urllib.parse import quote_plus, urlencode, urlsplit

import jwt
from django.core.cache import cache
from django.urls import reverse
from django.utils.translation import gettext as _

from hoardstuff.lookup.doubt import LONGEST, address, clean
from hoardstuff.plugins.web import ServiceError, send

from . import WELL_KNOWN, Service, post_quantum

log = logging.getLogger("hoardstuff.signing_in")

UNDER_WAY = "sso"  # in the session
ANSWER_WITHIN = 10 * 60
JUST_NOW = 5 * 60
KEEP = 60 * 60
KEEP_FAILURE = 30  # so that a service that is down can't hold up every worker here
TIMEOUT = (5, 10)
BAD_CLIENT = ("invalid_client", "unauthorized_client")
# Only kinds with a public key. With the others the client secret signs, or nothing does.
ALGORITHMS = (
    "RS256",
    "RS384",
    "RS512",
    "PS256",
    "PS384",
    "PS512",
    "ES256",
    "ES384",
    "ES512",
    "EdDSA",
    *post_quantum.KINDS,
)


class Refused(Exception):
    """Nobody gets in with this. The message is shown to the person."""


@dataclass(frozen=True)
class Somebody:
    """Who a service says is there."""

    issuer: str
    subject: str
    username: str = ""
    name: str = ""
    email: str = ""
    email_checked: bool = False  # the service made sure that it is theirs
    just_now: bool = False  # they proved it there a moment ago, not some day in a browser that is still open

    @property
    def label(self) -> str:
        return (self.email or self.username or self.name)[:254]


def _send(service: Service, url: str, **more):
    trusted = (service.key == "sso" and os.environ.get("HOARDSTUFF_SSO_CA_FILE")) or True
    status, answer = send(service.name, url, timeout=TIMEOUT, verify=trusted, **more)
    return status, answer if isinstance(answer, dict) else {}


def _cached(service: Service, what: str, fetch, fresh: bool):
    key = f"sso:{what}:{hashlib.sha256(service.issuer.encode()).hexdigest()}"
    held = None if fresh else cache.get(key)
    if held is None:
        try:
            held = {"found": fetch()}
        except ServiceError as error:
            held = {"error": str(error)}
        cache.set(key, held, KEEP if "found" in held else KEEP_FAILURE)
    if "error" in held:
        raise ServiceError(held["error"])
    return held["found"]


def about(service: Service, *, fresh: bool = False) -> dict:
    """What a service says about itself: its exact name and its addresses."""

    if not service.issuer.startswith("https://"):
        raise ServiceError(
            _("The address of %(name)s in Settings has to start with https://.") % {"name": service.name}
        )

    def fetch():
        status, found = _send(service, service.issuer.rstrip("/") + WELL_KNOWN)
        if status != 200:
            raise ServiceError(
                _("%(name)s has no sign-in service at %(issuer)s (it answered %(status)s).")
                % {"name": service.name, "issuer": service.issuer, "status": status}
            )
        if str(found.get("issuer")).rstrip("/") != service.issuer.rstrip("/"):
            raise ServiceError(
                _("%(name)s calls itself %(there)s, which isn't the address in Settings.")
                % {"name": service.name, "there": str(found.get("issuer"))[:200]}
            )
        for needed in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            if not address(found.get(needed), ("https",)):
                raise ServiceError(
                    _("%(name)s doesn't give an https address for its %(needed)s.")
                    % {"name": service.name, "needed": needed}
                )
        offered = found.get("id_token_signing_alg_values_supported") or ["RS256"]
        if not isinstance(offered, list) or not any(kind in ALGORITHMS for kind in offered):
            raise ServiceError(
                _("%(name)s doesn't sign with a key of its own. In Authentik, choose a signing key in the provider.")
                % {"name": service.name}
            )
        if not isinstance(found.get("token_endpoint_auth_methods_supported", []), list):
            del found["token_endpoint_auth_methods_supported"]
        return found

    return _cached(service, "about", fetch, fresh)


def _keys(service: Service, *, fresh: bool = False) -> list[dict]:
    def fetch():
        status, found = _send(service, about(service)["jwks_uri"])
        if status != 200 or not isinstance(found.get("keys"), list):
            raise ServiceError(_("%(name)s didn't give the keys it signs with.") % {"name": service.name})
        return [key for key in found["keys"] if isinstance(key, dict) and key.get("use", "sig") == "sig"]

    return _cached(service, "keys", fetch, fresh)


# ---- going there


def back_address(request, service: Service) -> str:
    return request.build_absolute_uri(reverse("sso_back", args=[service.key]))


def start(request, service: Service, after: str = "", again: bool = False, back: str = "", **more: str) -> str:
    """The address at the service to send someone to. With *again* they have to prove who they are even if they
    are signed in there. They return to *back* if it isn't for signing in, and *more* changes what is asked."""
    known = about(service)
    verifier = secrets.token_urlsafe(48)
    held = {
        "service": service.key,
        "state": secrets.token_urlsafe(24),
        "nonce": secrets.token_urlsafe(24),
        "verifier": verifier,
        "back": back or back_address(request, service),
        "after": after,
        "at": time.time(),
    }
    request.session[UNDER_WAY] = held
    asked = {
        "response_type": "code",
        "client_id": service.client_id,
        "redirect_uri": held["back"],
        "scope": "openid profile email",
        "state": held["state"],
        "nonce": held["nonce"],
        "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("="),
        "code_challenge_method": "S256",
    }
    if not service.asks_again:
        asked["prompt"] = "select_account"
    elif again:
        asked |= {"prompt": "login", "max_age": "0"}
    asked |= more
    there = known["authorization_endpoint"]
    return f"{there}{'&' if urlsplit(there).query else '?'}{urlencode(asked)}"


# ---- coming back


def finish(request, service: Service) -> tuple[Somebody, str]:
    """Who came back from the service, and the page they were going to."""
    somebody, _tokens, after = answered(request, service)
    return somebody, after


def answered(request, service: Service) -> tuple[Somebody, dict, str]:
    """The same, with the tokens that the service gave."""
    # Each trip is good for one answer, right or wrong.
    held = request.session.pop(UNDER_WAY, None)
    given = request.GET.get("state", "")
    if (
        not held
        or held["service"] != service.key
        or time.time() - held["at"] > ANSWER_WITHIN
        or not hmac.compare_digest(held["state"].encode(), given.encode())
    ):
        raise Refused(_("That took too long, or was started in another tab. Please try again."))
    known = about(service)
    if request.GET.get("iss", known["issuer"]) != known["issuer"]:  # RFC 9207
        raise Refused(_("That answer didn't come from %(name)s. Please try again.") % {"name": service.name})
    if error := request.GET.get("error"):
        log.warning("%s refused a sign-in: %r", service.name, error[:100])
        if error == "access_denied":
            raise Refused(_("%(name)s didn't let you in, or you said no there.") % {"name": service.name})
        raise Refused(_("%(name)s couldn't sign you in. The container's log says why.") % {"name": service.name})
    tokens = _tokens(service, known, request.GET.get("code", ""), held)
    claims = _claims(service, known, tokens.get("id_token"), held["nonce"])
    return _somebody(service, known, claims, tokens.get("access_token")), tokens, held["after"]


def _tokens(service: Service, known: dict, code: str, held: dict) -> dict:
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": held["back"],
        "code_verifier": held["verifier"],
    }
    status, answer = ask_tokens(service, known, form)
    if status != 200:
        problem = str(answer.get("error"))[:100]
        if problem in BAD_CLIENT:
            raise Refused(
                _("%(name)s doesn't accept HoardStuff's client ID and secret. Check them in Settings.")
                % {"name": service.name}
            )
        raise Refused(_("%(name)s couldn't finish signing you in. Please try again.") % {"name": service.name})
    return answer


def ask_tokens(service: Service, known: dict, form: dict) -> tuple[int, dict]:
    """What the service gives for a code or a refresh token."""
    headers = {}
    if "client_secret_basic" in (known.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]):
        login = f"{quote_plus(service.client_id)}:{quote_plus(service.client_secret)}"
        headers["Authorization"] = f"Basic {base64.b64encode(login.encode()).decode()}"
    else:
        form |= {"client_id": service.client_id, "client_secret": service.client_secret}
    status, answer = _send(service, known["token_endpoint"], form=form, headers=headers)
    if status != 200:
        log.warning("%s gave no token (%s, %r)", service.name, status, str(answer.get("error"))[:100])
    return status, answer


def _claims(service: Service, known: dict, token, nonce: str) -> dict:
    """What the ID token says, once everything about it holds."""
    try:
        header = jwt.get_unverified_header(token)
        algorithm = header.get("alg")
        if algorithm not in ALGORITHMS:
            log.warning("%s signs with %r, which needs a signing key instead", service.name, str(algorithm)[:20])
            raise Refused(
                _("%(name)s doesn't sign with a key of its own. Whoever runs it has to choose one.")
                % {"name": service.name}
            )
        key = _key(service, header.get("kid"))
        claims = jwt.decode(
            token,
            key if algorithm in post_quantum.KINDS else jwt.PyJWK(key, algorithm=algorithm),
            algorithms=[algorithm],
            audience=service.client_id,
            issuer=known["issuer"],
            leeway=60,
            options={"require": ["iss", "sub", "aud", "exp", "iat"]},
        )
        if clean(claims["sub"]) != claims["sub"]:
            raise jwt.InvalidTokenError("its name for them can't be kept")
        if not claims["sub"] or claims.get("azp", service.client_id) != service.client_id:
            raise jwt.InvalidTokenError("it is for someone else")
        if not hmac.compare_digest(str(claims.get("nonce")).encode(), nonce.encode()):
            raise jwt.InvalidTokenError("it is for another sign-in")
    except (jwt.PyJWTError, ValueError, TypeError, AttributeError, KeyError) as error:  # also a key that is none
        log.warning("What %s says can't be trusted: %s", service.name, str(error)[:200])
        raise Refused(
            _("What %(name)s answered couldn't be checked, so you aren't signed in.") % {"name": service.name}
        ) from error
    return clean(claims, LONGEST)


def _key(service: Service, name) -> dict:
    for fresh in (False, True):  # it may have changed keys since
        keys = _keys(service, fresh=fresh)
        found = [key for key in keys if key.get("kid") == name] if name else keys
        if len(found) == 1:
            return found[0]
    raise jwt.InvalidTokenError("it names no key that the service has")


def _somebody(service: Service, known: dict, claims: dict, access) -> Somebody:
    says = dict(claims)
    where = str(known.get("userinfo_endpoint"))
    if access and where.startswith("https://") and not (says.get("preferred_username") and says.get("email")):
        # Some, such as Authelia, only say here what someone is called.
        try:
            status, more = _send(service, where, headers={"Authorization": f"Bearer {access}"})
            if status == 200 and more.get("sub") == claims["sub"]:
                says = {**more, **claims}
        except ServiceError:
            pass  # only names are missing then

    def text(key: str) -> str:
        return says[key].strip() if isinstance(says.get(key), str) else ""

    proved = claims.get("auth_time")
    return Somebody(
        issuer=known["issuer"],
        subject=claims["sub"],
        username=text("preferred_username"),
        name=text("name"),
        email=text("email"),
        email_checked=says.get("email_verified") is True,
        just_now=service.asks_again and isinstance(proved, int | float) and abs(time.time() - proved) < JUST_NOW,
    )
