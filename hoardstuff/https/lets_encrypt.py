"""Certificates from Let's Encrypt, or another service that speaks ACME.

Whether a certificate is wanted is looked at when the container starts, when someone asks, and twice
an hour. A lock in the data folder leaves the work to one worker process. The proof that the name
leads here is a file that Let's Encrypt fetches over plain http, from port 80 of the name.
"""

import fcntl
import ipaddress
import json
import logging
import re
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import josepy
from acme import challenges, client, errors, messages
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from django.db import connections
from django.utils.translation import gettext as _

from hoardstuff import VERSION, env, https, siteconfig
from hoardstuff.jobs import every

from . import certificate

log = logging.getLogger(__name__)

DIRECTORY = "https://acme-v02.api.letsencrypt.org/directory"
# After a failure. Let's Encrypt allows five an hour, and a wrong port or name won't mend itself sooner.
RETRY_AFTER = 12 * 60 * 60
ASK_ABOUT_RENEWAL_EVERY = 6 * 60 * 60
PRIVATE_NAMES = ("local", "localhost", "lan", "internal", "home", "arpa", "test", "invalid")


class Failed(Exception):
    """Why there is no certificate. The message is shown to the person."""


def directory() -> str:
    return env.get("ACME_DIRECTORY", DIRECTORY)


def problem_with(host: str) -> str:
    """Why Let's Encrypt can't give this name a certificate, if that is plain beforehand."""
    if not host:
        return _("First save the address people open, starting with https://.")
    if directory() != DIRECTORY:  # someone's own service decides for itself
        return ""
    try:
        ipaddress.ip_address(host)
        return _("Let's Encrypt needs a name, such as hoard.example.org, and not an IP address.")
    except ValueError:
        pass
    if "." not in host or host.rsplit(".", 1)[1] in PRIVATE_NAMES:
        return _(
            "%(host)s only exists on your own network, so Let's Encrypt can't check it. Upload a certificate instead."
        ) % {"host": host}
    return ""


# ---- the proof


def _proofs():
    return certificate.folder() / "challenges"


def proof(token: str) -> str | None:
    """What to answer when a certificate service asks for this token."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", token):
        return None
    try:
        return (_proofs() / token).read_text()
    except OSError:
        return None


# ---- asking


class Network(client.ClientNetwork):
    """Sends a request again when the service no longer takes its one-time number, which can happen at
    any moment and says nothing about the request. The library itself only does so once."""

    def post(self, *args, **kwargs):
        for _again in range(4):
            try:
                return self._post_once(*args, **kwargs)
            except messages.Error as error:
                if error.code != "badNonce":
                    raise
        return super().post(*args, **kwargs)


def _client() -> client.ClientV2:
    """Signed in to the service, with an account made on first use."""
    path = certificate.folder() / "account.json"
    try:
        held = json.loads(path.read_text())
    except OSError, ValueError:
        held = {}
    known = held.get("directory") == directory()
    if known:
        key = josepy.JWK.from_json(held["key"])
    else:
        key = josepy.JWKRSA(key=rsa.generate_private_key(public_exponent=65537, key_size=2048))
    net = Network(key, user_agent=f"HoardStuff/{VERSION}")
    service = client.ClientV2(client.ClientV2.get_directory(directory(), net), net)
    if known:
        net.account = messages.RegistrationResource(uri=held["account"], body=messages.Registration())
        return service
    if service.external_account_required():
        raise Failed(_("This certificate service only serves accounts made on its website, which isn't supported."))
    # Asking for a certificate is agreeing to the terms: the Settings page and the guide say so.
    account = service.new_account(messages.NewRegistration.from_data(terms_of_service_agreed=True))
    certificate.write(
        path, json.dumps({"directory": directory(), "account": account.uri, "key": key.to_json()}).encode()
    )
    return service


def _reason(error: Exception) -> str:
    if isinstance(error, Failed):
        return str(error)
    if isinstance(error, errors.ValidationError):
        for failed in error.failed_authzrs:
            for challenge in failed.body.challenges:
                if challenge.error is not None:
                    return _(
                        "Let's Encrypt couldn't reach this server by its name: %(detail)s Port 80 of the name has to "
                        "lead here from the internet."
                    ) % {"detail": challenge.error.detail}
    if isinstance(error, messages.Error):
        return _("Let's Encrypt said no: %(detail)s") % {"detail": error.detail or error}
    if isinstance(error, errors.TimeoutError):
        return _("Let's Encrypt took too long to answer.")
    return _("Let's Encrypt couldn't be asked: %(error)s") % {"error": error}


def obtain(host: str) -> None:
    """Gets a certificate for the name and puts it in use."""
    if problem := problem_with(host):
        raise Failed(problem)
    service = _client()
    key = ec.generate_private_key(ec.SECP256R1())
    request = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([]))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        .sign(key, SHA256())
    )
    order = service.new_order(request.public_bytes(Encoding.PEM))
    placed = []
    try:
        for wanted in order.authorizations:
            if wanted.body.status == messages.STATUS_VALID:  # proven a little while ago
                continue
            offered = next((c for c in wanted.body.challenges if isinstance(c.chall, challenges.HTTP01)), None)
            if offered is None:
                raise Failed(_("This certificate service doesn't offer to check the name over http."))
            answer, content = offered.response_and_validation(service.net.key)
            path = _proofs() / offered.chall.encode("token")
            certificate.write(path, content.encode())
            placed.append(path)
            service.answer_challenge(offered, answer)
        done = service.poll_and_finalize(order, datetime.now() + timedelta(seconds=120))
    finally:
        for path in placed:
            path.unlink(missing_ok=True)
    private = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    certificate.save(done.fullchain_pem.encode(), private, certificate.LETS_ENCRYPT)
    log.info("Got a certificate for %s", host)


# ---- when to ask

_renew_at: tuple[tuple, float, datetime] = ((), 0, datetime.min)


def renew_at(details: certificate.Details) -> datetime:
    """When to replace the certificate: when its maker suggests, or after two thirds of its life."""
    global _renew_at
    if _renew_at[0] == (details.end, details.start) and time.monotonic() < _renew_at[1]:
        return _renew_at[2]
    moment = details.start + (details.end - details.start) * 2 / 3
    try:
        net = Network(user_agent=f"HoardStuff/{VERSION}")
        service = client.ClientV2(client.ClientV2.get_directory(directory(), net), net)
        suggested, _wait = service.renewal_time(certificate.saved().read_bytes())
        if suggested:
            moment = min(moment, suggested)
    except Exception as error:  # the certificate's own dates will do
        log.debug("Couldn't ask when to renew: %s", error)
    _renew_at = ((details.end, details.start), time.monotonic() + ASK_ABOUT_RENEWAL_EVERY, moment)
    return moment


def due(host: str) -> bool:
    state = certificate.state()
    if state.get("asked"):
        return True
    if state.get("error") and 0 <= time.time() - state.get("tried", 0) < RETRY_AFTER:
        return False
    details = certificate.current()
    if details is None or state.get("source") != certificate.LETS_ENCRYPT or not details.covers(host):
        return True
    return datetime.now(UTC) >= renew_at(details)


@contextmanager
def _alone():
    """Whether this process may do the work: only one at a time does."""
    certificate.folder().mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(certificate.folder() / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


@every(minutes=30)
def look() -> None:
    """One look at whether a certificate is wanted, and getting it."""
    if certificate.outside() or not siteconfig.enabled("lets_encrypt"):
        return
    with _alone() as alone:
        host = https.host()
        if not alone or not due(host):
            return
        try:
            obtain(host)
        except Exception as error:  # from the network, the service or the disk: all are shown the same way
            log.warning("No certificate for %s: %s", host or "this server", _reason(error))
            certificate.note(error=_reason(error), tried=time.time(), asked=0)


def ask() -> None:
    """Asks now, whatever happened before. `asked` is cleared once there is an answer."""
    certificate.note(asked=time.time(), error="")
    look_now()


def asking() -> bool:
    return 0 <= time.time() - certificate.state().get("asked", 0) < 180


def look_now() -> None:
    """Looks without waiting for the next turn, and without holding up a page."""

    def work():
        try:
            look()
        except Exception:
            log.exception("Looking after the certificate failed")
        finally:
            connections.close_all()

    threading.Thread(target=work, name="certificate", daemon=True).start()
