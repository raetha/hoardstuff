"""The second step of signing in: codes from an authenticator app, recovery codes and passkeys.

A person has two-step sign-in on as soon as they have an authenticator app or a passkey. Their
password alone then no longer lets them in. A passkey does by itself: it checks the device and
the person (`user_verification`), so it already is both steps.
"""

import base64
import hashlib
import hmac
import ipaddress
import json
import secrets
import struct
import time
from urllib.parse import quote, urlencode

import webauthn
from django.contrib.auth import login
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url, options_to_json
from webauthn.helpers.cose import COSEAlgorithmIdentifier
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from hoardstuff import siteconfig

from . import guesses
from .models import Passkey, RecoveryCode, User

STEP = 30  # seconds an authenticator code lasts
RECOVERY_CODES = 10
PENDING_FOR = 10 * 60  # how long a right password waits for the second step
CHALLENGE_FOR = 5 * 60
CONFIRMED_FOR = 15 * 60  # how long after signing in security settings can be changed
MAX_TRIES = 5
# What a new passkey may sign with, the best first: a device makes the first one it can. ML-DSA is post-quantum.
ALGORITHMS = [
    COSEAlgorithmIdentifier.ML_DSA_65,
    COSEAlgorithmIdentifier.ML_DSA_87,
    COSEAlgorithmIdentifier.ML_DSA_44,
    COSEAlgorithmIdentifier.EDDSA,
    COSEAlgorithmIdentifier.ECDSA_SHA_256,
    COSEAlgorithmIdentifier.RSASSA_PKCS1_v1_5_SHA_256,
]


class Refused(Exception):
    """What was given isn't right. The message is shown to the person."""


# ---- limiting guesses


def count_try(user) -> None:
    """Counts before checking, so guesses sent at the same moment can't slip past the limit."""
    if guesses.count(f"second-step:{user.pk}") > MAX_TRIES:
        raise Refused(_("Too many wrong tries. Wait 15 minutes, then try again."))


def clear_tries(user) -> None:
    guesses.forget(f"second-step:{user.pk}")


# ---- authenticator apps (RFC 6238)


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def totp(secret: str, step: int) -> str:
    digest = hmac.digest(base64.b32decode(secret), struct.pack(">Q", step), "sha1")
    offset = digest[-1] & 15
    number = int.from_bytes(digest[offset : offset + 4]) & 0x7FFFFFFF
    return f"{number % 1_000_000:06}"


def matching_step(secret: str, code: str) -> int | None:
    """The time step a code is for, allowing for a clock that is one step out."""
    code = "".join(code.split())
    now = int(time.time()) // STEP
    for step in (now, now - 1, now + 1):
        if hmac.compare_digest(totp(secret, step).encode(), code.encode()):
            return step
    return None


def totp_address(secret: str, user, server: str) -> str:
    label = quote(f"{server.replace(':', ' ')}:{user.username}")
    return f"otpauth://totp/{label}?{urlencode({'secret': secret, 'issuer': server}, quote_via=quote)}"


def use_code(user, code: str) -> None:
    count_try(user)
    step = matching_step(user.totp_secret, code) if user.totp_secret else None
    # Each code works once. The database decides, so two requests can't both use it.
    if step is None or not User.objects.filter(pk=user.pk, totp_step__lt=step).update(totp_step=step):
        raise Refused(_("That code isn't right. Codes change every 30 seconds and work once, so try the next one."))
    clear_tries(user)


# ---- recovery codes


def _digest(code: str) -> str:
    # The codes are random and long, so a plain hash is enough.
    return hashlib.sha256("".join(c for c in code.lower() if c.isalnum()).encode()).hexdigest()


def new_recovery_codes(user) -> list[str]:
    """Replaces the person's codes. This is the only time the new ones can be read."""
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"  # without letters and digits that look alike
    codes = [
        "-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(3)) for _ in range(RECOVERY_CODES)
    ]
    with transaction.atomic():
        user.recovery_codes.all().delete()
        RecoveryCode.objects.bulk_create(RecoveryCode(user=user, digest=_digest(code)) for code in codes)
    return codes


def use_recovery_code(user, code: str) -> None:
    count_try(user)
    if not user.recovery_codes.filter(digest=_digest(code)).delete()[0]:
        raise Refused(_("That recovery code isn't right, or was used before."))
    clear_tries(user)


# ---- turning it on and off


def both_steps_elsewhere(request) -> bool:
    """Whether they came from a service that asks for the second step itself. A program came by the token of someone
    who did."""
    if token := getattr(request, "token", None):
        return token.both_steps
    return bool(request.session.get("sso_both_steps"))


def must_add(request) -> bool:
    """Whether this server asks two-step sign-in of someone who doesn't have it. Coming from a service that is
    trusted with the second step is enough, for as long as it is trusted."""
    if both_steps_elsewhere(request) and siteconfig.enabled("sso_both_steps"):
        return False
    user, who = request.user, siteconfig.get("require_two_step")
    return (who == "everyone" or who == "admins" and user.is_staff) and not user.two_step


def turned_on(user) -> list[str]:
    """Called after adding a way to sign in. Gives the recovery codes if it was the first one."""
    return [] if user.recovery_codes.exists() else new_recovery_codes(user)


def tidy(user) -> None:
    """Called after removing a way to sign in: recovery codes go with the last one."""
    if not user.two_step:
        user.recovery_codes.all().delete()


def turn_off(user) -> None:
    with transaction.atomic():
        User.objects.filter(pk=user.pk).update(totp_secret="")
        user.passkeys.all().delete()
        user.recovery_codes.all().delete()
    user.totp_secret = ""
    clear_tries(user)


# ---- between the password and the second step


def start(request, user, after: str = "") -> bool:
    """Signs someone in whose password was right, or returns False when the second step is still needed."""
    if not user.two_step:
        login(request, user)
        return True
    request.session["second_step"] = {
        "user": user.pk,
        "after": after,
        "at": time.time(),
        # A password changed in the meantime ends the attempt.
        "password": user.get_session_auth_hash(),
    }
    return False


def pending(request) -> tuple[User | None, str]:
    held = request.session.get("second_step")
    if held and time.time() - held["at"] < PENDING_FOR:
        user = User.objects.filter(pk=held["user"], is_active=True).first()
        if user and hmac.compare_digest(user.get_session_auth_hash(), held["password"]):
            return user, held["after"]
    return None, ""


def finish(request, user) -> None:
    request.session.pop("second_step", None)
    login(request, user)


# ---- recently signed in


def confirm(request) -> None:
    request.session["confirmed_at"] = time.time()


def unconfirm(request) -> None:
    request.session.pop("confirmed_at", None)


def confirmed(request) -> bool:
    return time.time() - request.session.get("confirmed_at", 0) < CONFIRMED_FOR


# ---- passkeys


def site(request) -> str:
    """The name passkeys belong to: the host without its port."""
    return request.get_host().rsplit(":", 1)[0] if not request.get_host().endswith("]") else request.get_host()


def passkeys_work(request) -> bool:
    """Browsers only offer passkeys over https, or on this computer, and never for a bare IP address."""
    name = site(request)
    try:
        ipaddress.ip_address(name.strip("[]"))
        return False
    except ValueError:
        return request.is_secure() or name == "localhost" or name.endswith(".localhost")


def _origin(request) -> str:
    return f"{request.scheme}://{request.get_host()}"


def _hold(request, purpose: str, options, **more) -> str:
    held = {"challenge": bytes_to_base64url(options.challenge), "at": time.time(), **more}
    request.session[f"passkey_{purpose}"] = held
    return options_to_json(options)


def _take(request, purpose: str) -> dict:
    """What was asked of the browser. Each challenge is good for one answer."""
    held = request.session.pop(f"passkey_{purpose}", None)
    if not held or time.time() - held["at"] > CHALLENGE_FOR:
        raise Refused(_("That took too long. Please try again."))
    return held


def passkey_new_options(request, server: str) -> str:
    user = request.user
    mine = list(user.passkeys.filter(site=site(request)))
    # A random number stands for the person, so a passkey doesn't give away who they are here.
    handle = mine[0].handle if mine else secrets.token_hex(32)
    options = webauthn.generate_registration_options(
        rp_id=site(request),
        rp_name=server,
        user_id=bytes.fromhex(handle),
        user_name=user.username,
        user_display_name=str(user),
        supported_pub_key_algs=ALGORITHMS,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED
        ),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(p.credential)) for p in mine],
    )
    return _hold(request, "new", options, handle=handle)


def passkey_add(request, answer: str, name: str) -> Passkey:
    held = _take(request, "new")
    try:
        made = webauthn.verify_registration_response(
            credential=answer,
            expected_challenge=base64url_to_bytes(held["challenge"]),
            expected_rp_id=site(request),
            expected_origin=_origin(request),
            require_user_verification=True,
            supported_pub_key_algs=ALGORITHMS,
        )
    except Exception as error:  # the answer comes from outside and can be malformed in any way
        raise Refused(_("The passkey couldn't be checked, so it wasn't added. Please try again.")) from error
    credential = bytes_to_base64url(made.credential_id)
    passkey, new = Passkey.objects.get_or_create(
        digest=Passkey.digest_of(credential),
        defaults={
            "user": request.user,
            "credential": credential,
            "public_key": made.credential_public_key,
            "sign_count": made.sign_count,
            "handle": held["handle"],
            "site": site(request),
            "name": name.strip()[:60] or _("Passkey %(count)s") % {"count": request.user.passkeys.count() + 1},
        },
    )
    if not new:
        raise Refused(_("That passkey was added before."))
    return passkey


def passkey_use_options(request) -> str:
    options = webauthn.generate_authentication_options(
        rp_id=site(request), user_verification=UserVerificationRequirement.REQUIRED
    )
    if not request.user.is_authenticated:
        # Anyone can ask for this, so what is kept for them doesn't stay for weeks. Signing in undoes it.
        request.session.set_expiry(PENDING_FOR)
    return _hold(request, "use", options)


def passkey_check(request, answer: str) -> User:
    """The person a passkey belongs to, once its answer is proven."""
    held = _take(request, "use")
    wrong = _("That passkey isn't known here. It may have been removed from your account.")
    try:
        given = json.loads(answer)
        credential, handle = given["id"], given["response"].get("userHandle")
        digest = Passkey.digest_of(credential)
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise Refused(_("The passkey's answer couldn't be read. Please try again.")) from error
    with transaction.atomic():
        passkey = (
            Passkey.objects.select_for_update()
            .select_related("user")
            .filter(digest=digest, site=site(request), user__is_active=True)
            .first()
        )
        if passkey is None:
            raise Refused(wrong)
        try:
            if base64url_to_bytes(handle).hex() != passkey.handle:
                raise ValueError("the passkey is for someone else")
            used = webauthn.verify_authentication_response(
                credential=answer,
                expected_challenge=base64url_to_bytes(held["challenge"]),
                expected_rp_id=site(request),
                expected_origin=_origin(request),
                credential_public_key=bytes(passkey.public_key),
                credential_current_sign_count=passkey.sign_count,
                require_user_verification=True,
            )
        except Exception as error:  # as above
            raise Refused(_("The passkey couldn't be checked. Please try again.")) from error
        passkey.sign_count = used.new_sign_count
        passkey.last_used = timezone.now()
        passkey.save(update_fields=["sign_count", "last_used"])
    return passkey.user
